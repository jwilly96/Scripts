import bpy

def copy_node_tree_from_example(target_material, example_material, original_texture, color_attr_name):
    """
    Copies the node tree from example material to target material,
    while preserving the target's original texture and color attribute.
    """
    # Clear existing nodes in target material
    target_material.node_tree.nodes.clear()
    
    # Dictionary to map old nodes to new nodes
    node_mapping = {}
    
    # Copy all nodes from example material
    for old_node in example_material.node_tree.nodes:
        # Create new node of the same type
        new_node = target_material.node_tree.nodes.new(type=old_node.bl_idname)
        node_mapping[old_node] = new_node
        
        # Copy node location
        new_node.location = old_node.location
        
        # Copy node label and name
        new_node.label = old_node.label
        
        # Copy properties based on node type
        if old_node.type == 'TEX_IMAGE':
            # For image texture nodes, use the original material's texture
            if original_texture:
                new_node.image = original_texture
                print(f"  - Preserved original texture: {original_texture.name}")
            else:
                # If no original texture, copy from example
                new_node.image = old_node.image
        
        elif old_node.type == 'ATTRIBUTE':
            # For attribute nodes, use the material's first color attribute
            new_node.attribute_type = old_node.attribute_type
            if color_attr_name:
                new_node.attribute_name = color_attr_name
                print(f"  - Set color attribute: {color_attr_name}")
            else:
                new_node.attribute_name = old_node.attribute_name
        
        else:
            # Copy common properties for other node types
            # Copy input default values
            for i, old_input in enumerate(old_node.inputs):
                if i < len(new_node.inputs):
                    new_input = new_node.inputs[i]
                    if hasattr(old_input, 'default_value') and hasattr(new_input, 'default_value'):
                        try:
                            new_input.default_value = old_input.default_value
                        except:
                            pass
            
            # Copy specific properties based on node type
            if old_node.type == 'MIX':
                new_node.data_type = old_node.data_type
                new_node.blend_type = old_node.blend_type
                if hasattr(old_node, 'clamp_result'):
                    new_node.clamp_result = old_node.clamp_result
            
            elif old_node.type == 'VALTORGB':  # ColorRamp
                # Copy color ramp
                new_node.color_ramp.color_mode = old_node.color_ramp.color_mode
                new_node.color_ramp.interpolation = old_node.color_ramp.interpolation
                # Clear default elements
                while len(new_node.color_ramp.elements) > 2:
                    new_node.color_ramp.elements.remove(new_node.color_ramp.elements[0])
                # Copy elements
                for i, element in enumerate(old_node.color_ramp.elements):
                    if i < len(new_node.color_ramp.elements):
                        new_element = new_node.color_ramp.elements[i]
                    else:
                        new_element = new_node.color_ramp.elements.new(element.position)
                    new_element.position = element.position
                    new_element.color = element.color
            
            elif old_node.type == 'MATH':
                new_node.operation = old_node.operation
                if hasattr(old_node, 'use_clamp'):
                    new_node.use_clamp = old_node.use_clamp
    
    # Copy all links
    for old_link in example_material.node_tree.links:
        old_from_node = old_link.from_node
        old_to_node = old_link.to_node
        
        if old_from_node in node_mapping and old_to_node in node_mapping:
            new_from_node = node_mapping[old_from_node]
            new_to_node = node_mapping[old_to_node]
            
            from_socket = new_from_node.outputs[old_link.from_socket.name]
            to_socket = new_to_node.inputs[old_link.to_socket.name]
            
            target_material.node_tree.links.new(from_socket, to_socket)


def get_material_texture(material):
    """
    Gets the image texture from a material's Base Color input.
    """
    if not material.use_nodes:
        return None
    
    for node in material.node_tree.nodes:
        if node.type == 'BSDF_PRINCIPLED':
            base_color_input = node.inputs.get('Base Color')
            if base_color_input and base_color_input.is_linked:
                # Traverse backwards to find texture
                connected_node = base_color_input.links[0].from_node
                
                # Check if directly connected to texture
                if connected_node.type == 'TEX_IMAGE':
                    return connected_node.image
                
                # Check if connected through other nodes (like mix nodes)
                for node_check in material.node_tree.nodes:
                    if node_check.type == 'TEX_IMAGE' and node_check.image:
                        return node_check.image
    
    return None


def get_first_color_attribute():
    """
    Gets the first color attribute name from the active mesh object.
    """
    if bpy.context.active_object and bpy.context.active_object.type == 'MESH':
        mesh = bpy.context.active_object.data
        if mesh.color_attributes:
            return mesh.color_attributes[0].name
    return None


def apply_example_shader_to_all():
    """
    Applies the EXAMPLE_SHADER node setup to all materials in the project.
    """
    # Find the example shader
    example_shader = bpy.data.materials.get("EXAMPLE_SHADER")
    
    if not example_shader:
        print("ERROR: EXAMPLE_SHADER material not found in project!")
        return
    
    if not example_shader.use_nodes:
        print("ERROR: EXAMPLE_SHADER does not use nodes!")
        return
    
    print(f"Found EXAMPLE_SHADER with {len(example_shader.node_tree.nodes)} nodes")
    print(f"{'='*50}")
    
    # Get the first color attribute name
    default_color_attr = get_first_color_attribute()
    if default_color_attr:
        print(f"Default color attribute: {default_color_attr}")
    else:
        print("No color attributes found, will use 'Col' as default")
        default_color_attr = "Col"
    
    print(f"{'='*50}\n")
    
    processed_count = 0
    skipped_count = 0
    
    for material in bpy.data.materials:
        # Skip the example shader itself
        if material.name == "EXAMPLE_SHADER":
            print(f"Skipping EXAMPLE_SHADER (source material)")
            skipped_count += 1
            continue
        
        print(f"Processing: {material.name}")
        
        # Get the original texture from this material
        original_texture = get_material_texture(material)
        
        # Enable nodes if not already enabled
        if not material.use_nodes:
            material.use_nodes = True
        
        # Copy the node tree from example shader
        copy_node_tree_from_example(material, example_shader, original_texture, default_color_attr)
        
        processed_count += 1
        print(f"  ✓ Complete\n")
    
    print(f"{'='*50}")
    print(f"Processed: {processed_count} materials")
    print(f"Skipped: {skipped_count} materials")
    print(f"{'='*50}")


# Run the script
if __name__ == "__main__":
    apply_example_shader_to_all()