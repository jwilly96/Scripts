import bpy

# Iterate through all selected objects
for obj in bpy.context.selected_objects:
    # Check if the object is a mesh
    if obj.type == 'MESH':
        # Check if the object has color attributes
        if obj.data.color_attributes:
            # Try to find the "ao" color attribute
            ao_attribute = obj.data.color_attributes.get("lighting")

            if ao_attribute:
                # Set it as the active color attribute
                obj.data.color_attributes.active_color = ao_attribute
                print(f"Set active color attribute to 'lighting' for object: {obj.name}")
            else:
                print(f"Warning: Object '{obj.name}' does not have a color attribute named 'lighting'")
        else:
            print(f"Warning: Object '{obj.name}' has no color attributes")
    else:
        print(f"Skipped non-mesh object: {obj.name}")

print("Done!")
