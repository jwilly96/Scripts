bl_info = {
    "name": "AO & Lighting Baker",
    "author": "Your Name",
    "version": (1, 0, 0),
    "blender": (3, 0, 0),
    "location": "View3D > Sidebar > AO Baker",
    "description": "Bake ambient occlusion and diffuse lighting to vertex colors with adaptive subdivision",
    "category": "Mesh",
}

import bpy
import bmesh
import mathutils
from mathutils import Vector
import math
import os

# ============================================================================
# CORE FUNCTIONS (same as before)
# ============================================================================

def ensure_vertex_color_layer(obj, layer_name="AO"):
    """Ensure the object has a vertex color layer"""
    mesh = obj.data
    
    print(f"  Ensuring vertex color layer '{layer_name}' for {obj.name}")
    print(f"  Mesh data block: {mesh.name}")
    print(f"  Existing layers: {[vc.name for vc in mesh.vertex_colors]}")
    
    if not mesh.vertex_colors:
        print(f"  Creating first vertex color layer: {layer_name}")
        vcol = mesh.vertex_colors.new(name=layer_name)
    elif layer_name not in mesh.vertex_colors:
        print(f"  Adding new vertex color layer: {layer_name}")
        vcol = mesh.vertex_colors.new(name=layer_name)
    else:
        print(f"  Using existing layer: {layer_name}")
        vcol = mesh.vertex_colors[layer_name]
    
    # Make sure it's the active layer for this specific mesh
    mesh.vertex_colors.active = vcol
    print(f"  Active layer set to: {mesh.vertex_colors.active.name}")
    print(f"  Layer has {len(vcol.data)} color entries")
    
    return vcol

def calculate_ao_for_vertex(obj, vertex, samples=32, distance=10.0, debug=False):
    """Calculate ambient occlusion value for a vertex using ray casting"""
    mesh = obj.data
    world_pos = obj.matrix_world @ vertex.co
    world_normal = obj.matrix_world.to_3x3() @ vertex.normal
    world_normal.normalize()
    
    hit_count = 0
    total_rays = 0
    
    # Create a more robust tangent space for the normal
    if abs(world_normal.z) < 0.999:
        tangent = world_normal.cross(Vector((0, 0, 1)))
    else:
        tangent = world_normal.cross(Vector((1, 0, 0)))
    tangent.normalize()
    bitangent = world_normal.cross(tangent)
    bitangent.normalize()
    
    # Sample hemisphere around vertex normal
    for i in range(samples):
        # Generate random direction in hemisphere using Fibonacci sphere
        phi = math.acos(1.0 - (i + 0.5) / samples)
        theta = math.pi * (1.0 + 5.0**0.5) * i
        
        # Convert spherical to cartesian (in tangent space)
        x = math.sin(phi) * math.cos(theta)
        y = math.sin(phi) * math.sin(theta)
        z = math.cos(phi)
        
        # Transform to world space
        sample_dir = tangent * x + bitangent * y + world_normal * z
        sample_dir.normalize()
        
        # Start ray slightly away from surface to avoid self-intersection
        ray_origin = world_pos + world_normal * 0.01
        
        # Cast ray
        result = bpy.context.scene.ray_cast(
            bpy.context.view_layer.depsgraph,
            ray_origin,
            sample_dir,
            distance=distance
        )
        
        total_rays += 1
        if result[0]:  # Hit something
            hit_count += 1
    
    # Return occlusion factor (0 = fully occluded, 1 = no occlusion)
    ao_value = 1.0 - (hit_count / samples)
    return ao_value

def bake_ao_to_vertex_colors(obj, layer_name="AO", samples=32, distance=10.0):
    """Bake ambient occlusion to vertex colors"""
    print(f"Baking AO for {obj.name}...")
    print(f"Settings: samples={samples}, distance={distance}")
    print(f"Object has {len(obj.data.vertices)} vertices")
    
    # Ensure we're in object mode
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    
    # Get or create vertex color layer - store reference
    vcol_layer = ensure_vertex_color_layer(obj, layer_name)
    
    mesh = obj.data
    
    # Calculate AO for each vertex
    vertex_ao = {}
    ao_values_list = []
    
    for i, vert in enumerate(mesh.vertices):
        ao_val = calculate_ao_for_vertex(obj, vert, samples, distance)
        vertex_ao[i] = ao_val
        ao_values_list.append(ao_val)
        
        if i % 100 == 0:
            print(f"Vertex {i+1}/{len(mesh.vertices)}: AO = {ao_val:.3f}")
    
    # Print statistics
    if ao_values_list:
        print(f"\n=== AO Statistics ===")
        print(f"Min AO: {min(ao_values_list):.3f}")
        print(f"Max AO: {max(ao_values_list):.3f}")
        print(f"Avg AO: {sum(ao_values_list)/len(ao_values_list):.3f}")
        print(f"=====================\n")
    
    # Apply to vertex colors (per loop) - use the stored reference
    for poly in mesh.polygons:
        for loop_idx in poly.loop_indices:
            loop = mesh.loops[loop_idx]
            ao_val = vertex_ao[loop.vertex_index]
            vcol_layer.data[loop_idx].color = (ao_val, ao_val, ao_val, 1.0)
    
    # Update mesh
    mesh.update()
    
    print(f"AO baked to '{layer_name}' attribute on {obj.name}")
    
    return vertex_ao

def calculate_diffuse_lighting_for_vertex(obj, vertex, lights=None, energy_scale=1.0, light_multipliers=None, shadow_softness=0.5, debug=False):
    """Calculate diffuse lighting for a vertex from scene lights"""
    if lights is None:
        lights = [l for l in bpy.context.scene.objects if l.type == 'LIGHT']
    
    if not lights:
        return (0.0, 0.0, 0.0)
    
    if light_multipliers is None:
        light_multipliers = {}
    
    world_pos = obj.matrix_world @ vertex.co
    world_normal = obj.matrix_world.to_3x3() @ vertex.normal
    world_normal.normalize()
    
    accumulated_color = Vector((0.0, 0.0, 0.0))
    
    for light in lights:
        light_pos = light.matrix_world.translation
        light_data = light.data
        
        # Get individual light multiplier
        light_mult = light_multipliers.get(light.name, 1.0)
        
        # Calculate light direction
        if light_data.type == 'SUN':
            light_dir = -light.matrix_world.to_3x3().col[2].normalized()
            distance = 1000.0
        else:
            to_light = light_pos - world_pos
            distance = to_light.length
            if distance < 0.001:
                continue
            light_dir = to_light / distance
        
        # Calculate diffuse lighting (Lambertian)
        n_dot_l = max(0.0, world_normal.dot(light_dir))
        
        if n_dot_l < 0.001:
            continue
        
        # Check if light is blocked (shadow ray)
        ray_result = bpy.context.scene.ray_cast(
            bpy.context.view_layer.depsgraph,
            world_pos + world_normal * 0.01,
            light_dir,
            distance=distance - 0.02 if light_data.type != 'SUN' else 1000.0
        )
        
        # Apply shadow softness - instead of binary, use a gradient
        if ray_result[0]:
            # In shadow, but not completely black
            shadow_factor = shadow_softness  # 0.0 = hard black, 1.0 = no shadows
            if debug:
                print(f"    Light {light.name}: IN SHADOW, shadow_factor={shadow_factor}")
        else:
            shadow_factor = 1.0  # Fully lit
            if debug:
                print(f"    Light {light.name}: NOT IN SHADOW, shadow_factor={shadow_factor}")
        
        # Get light color and energy
        light_color = Vector(light_data.color[:3])
        energy = light_data.energy * energy_scale * light_mult
        
        # Get actual light type
        light_type = light_data.type
        
        # Calculate attenuation
        if light_type == 'POINT':
            attenuation = energy / (distance * distance + 1.0)
        elif light_type == 'SPOT':
            light_forward = -light.matrix_world.to_3x3().col[2].normalized()
            spot_dot = (-light_dir).dot(light_forward)
            spot_angle = light_data.spot_size / 2.0
            
            if spot_dot < math.cos(spot_angle):
                continue
            
            blend = light_data.spot_blend
            spot_factor = 1.0
            if blend > 0:
                falloff_angle = spot_angle * (1.0 - blend)
                if spot_dot < math.cos(falloff_angle):
                    angle = math.acos(max(-1.0, min(1.0, spot_dot)))
                    t = (spot_angle - angle) / (spot_angle - falloff_angle)
                    spot_factor = t * t * (3.0 - 2.0 * t)
            
            attenuation = (energy / (distance * distance + 1.0)) * spot_factor
        elif light_type == 'AREA':
            attenuation = energy / (distance * distance + 1.0)
        else:  # SUN
            attenuation = energy
        
        # Accumulate light contribution with shadow factor
        contribution = light_color * n_dot_l * attenuation * shadow_factor
        accumulated_color += contribution
        
        if debug:
            print(f"    Contribution: {contribution}, Running total: {accumulated_color}")
    
    # Normalize by max component to preserve color ratios
    max_component = max(accumulated_color[0], accumulated_color[1], accumulated_color[2])
    
    if max_component > 1.0:
        scale_factor = 1.0 / max_component
        final_color = accumulated_color * scale_factor
    else:
        final_color = accumulated_color
    
    # Subtle gamma adjustment
    final_color = Vector((
        final_color[0] ** 0.9,
        final_color[1] ** 0.9,
        final_color[2] ** 0.9
    ))
    
    # Clamp to [0, 1]
    final_color = Vector((
        min(1.0, max(0.0, final_color[0])),
        min(1.0, max(0.0, final_color[1])),
        min(1.0, max(0.0, final_color[2]))
    ))
    
    return final_color

def bake_diffuse_lighting_to_vertex_colors(obj, layer_name="Lighting", energy_scale=1.0, light_multipliers=None, exclude_lights=None, shadow_softness=0.5, debug=False):
    """Bake diffuse lighting to vertex colors"""
    print(f"Baking diffuse lighting for {obj.name}...")
    print(f"Shadow softness: {shadow_softness}")
    
    # Get all lights
    all_lights = [l for l in bpy.context.scene.objects if l.type == 'LIGHT']
    
    # Filter excluded
    if exclude_lights:
        lights = [l for l in all_lights if l.name not in exclude_lights]
    else:
        lights = all_lights
    
    print(f"Using {len(lights)} light(s)")
    
    if not lights:
        print("Warning: No lights in scene!")
        return {}
    
    # Ensure object mode
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    
    # Get or create vertex color layer - store reference
    vcol_layer = ensure_vertex_color_layer(obj, layer_name)
    
    mesh = obj.data
    
    # Calculate lighting for each vertex
    vertex_lighting = {}
    
    for i, vert in enumerate(mesh.vertices):
        is_debug = debug and i < 2
        light_color = calculate_diffuse_lighting_for_vertex(obj, vert, lights, energy_scale, light_multipliers, shadow_softness, debug=is_debug)
        vertex_lighting[i] = light_color
        
        if i % 100 == 0 or is_debug:
            print(f"Vertex {i+1}/{len(mesh.vertices)}: RGB({light_color[0]:.3f}, {light_color[1]:.3f}, {light_color[2]:.3f})")
    
    # Apply to vertex colors - use the stored reference
    for poly in mesh.polygons:
        for loop_idx in poly.loop_indices:
            loop = mesh.loops[loop_idx]
            light_color = vertex_lighting[loop.vertex_index]
            vcol_layer.data[loop_idx].color = (light_color[0], light_color[1], light_color[2], 1.0)
    
    # Update mesh
    mesh.update()
    
    print(f"Lighting baked to '{layer_name}' attribute on {obj.name}")
    print("Diffuse lighting bake complete\n")
    
    return vertex_lighting

def subdivide_high_variation_faces(obj, vertex_ao, variation_threshold=0.15, max_iterations=2):
    """Subdivide faces that have high AO variation"""
    print(f"Subdividing faces with AO variation > {variation_threshold}...")
    
    # Switch to edit mode
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode='EDIT')
    
    bm = bmesh.from_edit_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    
    for iteration in range(max_iterations):
        faces_to_subdivide = []
        
        # Find faces with high variation
        for face in bm.faces:
            if len(face.verts) < 3:
                continue
            
            ao_values = [vertex_ao.get(v.index, 0.5) for v in face.verts]
            
            if not ao_values:
                continue
            
            avg = sum(ao_values) / len(ao_values)
            variance = sum((v - avg) ** 2 for v in ao_values) / len(ao_values)
            std_dev = math.sqrt(variance)
            
            if std_dev > variation_threshold:
                faces_to_subdivide.append(face)
        
        if not faces_to_subdivide:
            print(f"No more faces to subdivide at iteration {iteration + 1}")
            break
        
        print(f"Iteration {iteration + 1}: Subdividing {len(faces_to_subdivide)} faces")
        
        # Only subdivide edges where BOTH adjacent faces need subdivision
        edges_to_subdivide = set()
        
        for face in faces_to_subdivide:
            for edge in face.edges:
                linked_faces = edge.link_faces
                
                if len(linked_faces) == 1:
                    edges_to_subdivide.add(edge)
                else:
                    both_need_subdivision = all(f in faces_to_subdivide for f in linked_faces)
                    if both_need_subdivision:
                        edges_to_subdivide.add(edge)
        
        # For faces that still need subdivision but don't have their edges added, use poke
        faces_to_poke = []
        for face in faces_to_subdivide:
            has_subdivided_edge = any(e in edges_to_subdivide for e in face.edges)
            if not has_subdivided_edge and len(face.verts) > 3:
                faces_to_poke.append(face)
        
        # Subdivide selected edges
        if edges_to_subdivide:
            bmesh.ops.subdivide_edges(
                bm,
                edges=list(edges_to_subdivide),
                cuts=1,
                use_grid_fill=True
            )
        
        # Poke faces that need internal subdivision only
        if faces_to_poke:
            bmesh.ops.poke(bm, faces=faces_to_poke)
        
        bmesh.update_edit_mesh(obj.data)
        bm = bmesh.from_edit_mesh(obj.data)
        bm.faces.ensure_lookup_table()
    
    bm.free()
    bpy.ops.object.mode_set(mode='OBJECT')
    
    print("Subdivision complete")

# ============================================================================
# ADDON UI AND OPERATORS
# ============================================================================

class AOBakerProperties(bpy.types.PropertyGroup):
    # AO Settings
    ao_samples: bpy.props.IntProperty(
        name="AO Samples",
        description="Number of rays per vertex for AO calculation",
        default=32,
        min=4,
        max=256
    )
    ao_distance: bpy.props.FloatProperty(
        name="AO Distance",
        description="Maximum ray distance for AO",
        default=2.0,
        min=0.1,
        max=100.0
    )
    
    # Lighting Settings
    lighting_energy_scale: bpy.props.FloatProperty(
        name="Energy Scale",
        description="Global light energy multiplier",
        default=1.0,
        min=0.001,
        max=10.0
    )
    shadow_softness: bpy.props.FloatProperty(
        name="Shadow Softness",
        description="How bright shadowed areas are (0=black shadows, 1=no shadows)",
        default=0.3,
        min=0.0,
        max=1.0
    )
    
    # Subdivision Settings
    variation_threshold: bpy.props.FloatProperty(
        name="Variation Threshold",
        description="AO variation threshold for subdivision",
        default=0.15,
        min=0.01,
        max=1.0
    )
    max_subdivisions: bpy.props.IntProperty(
        name="Max Subdivisions",
        description="Maximum subdivision iterations",
        default=2,
        min=0,
        max=5
    )
    
    # Options
    bake_ao: bpy.props.BoolProperty(
        name="Bake AO",
        description="Bake ambient occlusion",
        default=True
    )
    bake_lighting: bpy.props.BoolProperty(
        name="Bake Lighting",
        description="Bake diffuse lighting",
        default=True
    )
    do_subdivision: bpy.props.BoolProperty(
        name="Adaptive Subdivision",
        description="Subdivide faces with high AO variation",
        default=True
    )

class MESH_OT_bake_ao_lighting(bpy.types.Operator):
    """Bake AO and Lighting to Vertex Colors"""
    bl_idname = "mesh.bake_ao_lighting"
    bl_label = "Bake AO & Lighting"
    bl_options = {'REGISTER', 'UNDO'}
    
    def execute(self, context):
        # Clear console
        os.system('cls' if os.name == 'nt' else 'clear')
        
        obj = context.active_object
        
        if not obj or obj.type != 'MESH':
            self.report({'ERROR'}, "Please select a mesh object")
            return {'CANCELLED'}
        
        props = context.scene.ao_baker_props
        
        print(f"\n{'='*50}")
        print(f"AO Baker Starting")
        print(f"Object: {obj.name}")
        print(f"{'='*50}\n")
        
        # Bake lighting first (before subdivision)
        if props.bake_lighting:
            bake_diffuse_lighting_to_vertex_colors(
                obj, 
                layer_name="Lighting", 
                energy_scale=props.lighting_energy_scale,
                shadow_softness=props.shadow_softness,
                debug=True
            )
        
        # Bake AO
        vertex_ao = None
        if props.bake_ao:
            vertex_ao = bake_ao_to_vertex_colors(
                obj, 
                layer_name="AO", 
                samples=props.ao_samples, 
                distance=props.ao_distance
            )
        
        # Subdivide
        if props.do_subdivision and vertex_ao:
            subdivide_high_variation_faces(
                obj, 
                vertex_ao, 
                props.variation_threshold, 
                props.max_subdivisions
            )
            
            # Re-bake after subdivision
            if props.bake_ao:
                print("\nRe-baking AO after subdivision...")
                bake_ao_to_vertex_colors(
                    obj, 
                    layer_name="AO", 
                    samples=props.ao_samples, 
                    distance=props.ao_distance
                )
            
            if props.bake_lighting:
                print("\nRe-baking lighting after subdivision...")
                bake_diffuse_lighting_to_vertex_colors(
                    obj, 
                    layer_name="Lighting", 
                    energy_scale=props.lighting_energy_scale,
                    shadow_softness=props.shadow_softness
                )
        
        print("\nProcess complete!")
        self.report({'INFO'}, "Baking complete!")
        
        return {'FINISHED'}

class VIEW3D_PT_ao_baker_panel(bpy.types.Panel):
    """Creates a Panel in the 3D Viewport sidebar"""
    bl_label = "AO & Lighting Baker"
    bl_idname = "VIEW3D_PT_ao_baker"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'AO Baker'
    
    def draw(self, context):
        layout = self.layout
        props = context.scene.ao_baker_props
        
        # Show selected object count - use bpy.data.objects to check selection
        selected_meshes = [obj for obj in bpy.data.objects if obj.select_get() and obj.type == 'MESH']
        box = layout.box()
        if selected_meshes:
            box.label(text=f"Selected: {len(selected_meshes)} mesh(es)", icon='OBJECT_DATA')
            # Show first few object names
            if len(selected_meshes) <= 3:
                for obj in selected_meshes:
                    box.label(text=f"  • {obj.name}", icon='MESH_DATA')
            else:
                for obj in selected_meshes[:2]:
                    box.label(text=f"  • {obj.name}", icon='MESH_DATA')
                box.label(text=f"  ... and {len(selected_meshes) - 2} more", icon='MESH_DATA')
        else:
            box.label(text="No mesh objects selected", icon='ERROR')
        
        layout.separator()
        
        # Options
        box = layout.box()
        box.label(text="Bake Options:", icon='SETTINGS')
        box.prop(props, "bake_ao")
        box.prop(props, "bake_lighting")
        box.prop(props, "do_subdivision")
        
        # AO Settings
        if props.bake_ao:
            box = layout.box()
            box.label(text="AO Settings:", icon='SHADING_RENDERED')
            box.prop(props, "ao_samples")
            box.prop(props, "ao_distance")
        
        # Lighting Settings
        if props.bake_lighting:
            box = layout.box()
            box.label(text="Lighting Settings:", icon='LIGHT')
            box.prop(props, "lighting_energy_scale")
            box.prop(props, "shadow_softness", slider=True)
        
        # Subdivision Settings
        if props.do_subdivision:
            box = layout.box()
            box.label(text="Subdivision Settings:", icon='MOD_SUBSURF')
            box.prop(props, "variation_threshold")
            box.prop(props, "max_subdivisions")
        
        # Bake Button
        layout.separator()
        row = layout.row()
        row.scale_y = 2.0
        row.operator("mesh.bake_ao_lighting", icon='RENDER_STILL')

# ============================================================================
# REGISTRATION
# ============================================================================

classes = (
    AOBakerProperties,
    MESH_OT_bake_ao_lighting,
    VIEW3D_PT_ao_baker_panel,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.ao_baker_props = bpy.props.PointerProperty(type=AOBakerProperties)

def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.ao_baker_props

if __name__ == "__main__":
    register()