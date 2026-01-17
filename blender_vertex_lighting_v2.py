bl_info = {
    "name": "AO & Lighting Baker",
    "author": "John Novak",
    "version": (1, 1, 0),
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

# Clear console
os.system('cls' if os.name == 'nt' else 'clear')

# ============================================================================
# CORE FUNCTIONS
# ============================================================================

def ensure_vertex_color_layer(obj, layer_name="ao"):
    """Ensure the object has a vertex color layer"""
    mesh = obj.data
    
    print(f"  Ensuring vertex color layer '{layer_name}' for {obj.name}")
    print(f"    Mesh: {mesh.name} (ID: {mesh.as_pointer()})")
    
    if not mesh.vertex_colors:
        vcol = mesh.vertex_colors.new(name=layer_name)
        print(f"    Created first layer: {layer_name}")
    elif layer_name not in mesh.vertex_colors:
        vcol = mesh.vertex_colors.new(name=layer_name)
        print(f"    Created new layer: {layer_name}")
    else:
        vcol = mesh.vertex_colors[layer_name]
        print(f"    Using existing layer: {layer_name}")
    
    mesh.vertex_colors.active = vcol
    print(f"    Active layer: {mesh.vertex_colors.active.name}")
    print(f"    Layer data entries: {len(vcol.data)}")
    
    return vcol

def create_mask_vertex_color_layers(obj):
    """Create blend_mask (black) and shadow_mask (white) vertex color layers if they don't exist"""
    mesh = obj.data
    
    # Create blend_mask (pure black) if it doesn't exist
    if mesh.attributes.get("blend_mask") is None:
        print(f"  Creating 'blend_mask' vertex color layer (pure black)...")
        blend_mask = mesh.vertex_colors.new(name="blend_mask")
        for poly in mesh.polygons:
            for loop_idx in poly.loop_indices:
                blend_mask.data[loop_idx].color = (0.0, 0.0, 0.0, 1.0)
        print(f"    ✓ Created 'blend_mask' layer")
    else:
        print(f"    'blend_mask' attribute already exists, skipping")
    
    # Create shadow_mask (pure white) if it doesn't exist
    if mesh.attributes.get("shadow_mask") is None:
        print(f"  Creating 'shadow_mask' vertex color layer (pure white)...")
        shadow_mask = mesh.vertex_colors.new(name="shadow_mask")
        for poly in mesh.polygons:
            for loop_idx in poly.loop_indices:
                shadow_mask.data[loop_idx].color = (1.0, 1.0, 1.0, 1.0)
        print(f"    ✓ Created 'shadow_mask' layer")
    else:
        print(f"    'shadow_mask' attribute already exists, skipping")
    
    mesh.update()

def ensure_minimum_uv_maps(obj, minimum=2):
    """Ensure the object has at least the minimum number of UV maps"""
    mesh = obj.data
    
    current_count = len(mesh.uv_layers)
    print(f"  Checking UV maps: {current_count} found")
    
    if current_count < minimum:
        maps_to_add = minimum - current_count
        print(f"    Adding {maps_to_add} UV map(s) to reach minimum of {minimum}...")
        for i in range(maps_to_add):
            new_uv = mesh.uv_layers.new(name=f"UVMap_{current_count + i + 1}" if current_count + i > 0 else "UVMap")
            print(f"    ✓ Created UV map: {new_uv.name}")
        mesh.update()
    else:
        print(f"    ✓ UV maps requirement met ({current_count} >= {minimum})")

def calculate_ao_for_vertex(obj, vertex, samples=32, distance=10.0, ao_softness=0.0):
    """Calculate ambient occlusion value for a vertex using ray casting"""
    world_pos = obj.matrix_world @ vertex.co
    world_normal = obj.matrix_world.to_3x3() @ vertex.normal
    world_normal.normalize()
    
    hit_count = 0
    
    # Create tangent space for hemisphere sampling
    if abs(world_normal.z) < 0.999:
        tangent = world_normal.cross(Vector((0, 0, 1)))
    else:
        tangent = world_normal.cross(Vector((1, 0, 0)))
    tangent.normalize()
    bitangent = world_normal.cross(tangent)
    bitangent.normalize()
    
    # Use improved sampling: Fibonacci sphere with cosine weighting
    # This gives better distribution and reduces noise
    golden_ratio = (1.0 + 5.0**0.5) / 2.0
    
    for i in range(samples):
        # Fibonacci sphere points
        theta = 2.0 * math.pi * i / golden_ratio
        phi = math.acos(1.0 - 2.0 * (i + 0.5) / samples)
        
        # Only use upper hemisphere (phi from 0 to pi/2)
        # Remap to hemisphere
        phi = phi * 0.5
        
        # Cosine-weighted: samples closer to normal are more important
        cos_phi = math.cos(phi)
        sin_phi = math.sin(phi)
        
        x = sin_phi * math.cos(theta)
        y = sin_phi * math.sin(theta)
        z = cos_phi
        
        # Transform to world space
        sample_dir = tangent * x + bitangent * y + world_normal * z
        sample_dir.normalize()
        
        # Small offset to avoid self-intersection
        # Use slightly larger offset for more stability
        ray_origin = world_pos + world_normal * 0.001
        
        result = bpy.context.scene.ray_cast(
            bpy.context.view_layer.depsgraph,
            ray_origin,
            sample_dir,
            distance=distance
        )

        # Only count the hit if the object is not hidden
        if result[0]:
            hit_obj = result[4]
            if hit_obj and not hit_obj.hide_get():
                hit_count += 1
    
    # Calculate AO with softness adjustment
    raw_ao = 1.0 - (hit_count / samples)
    ao_value = raw_ao + (1.0 - raw_ao) * ao_softness
    
    return ao_value

def bake_ao_to_vertex_colors(obj, layer_name="ao", samples=32, distance=10.0, ao_softness=0.0, smooth_iterations=0, smooth_blend=0.5, exclude_vertex_group=""):
    """Bake ambient occlusion to vertex colors with optional smoothing"""
    print(f"  Baking AO for {obj.name}...")

    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')

    vcol_layer = ensure_vertex_color_layer(obj, layer_name)
    mesh = obj.data

    # Get the exclude vertex group if specified
    exclude_group = None
    exclude_group_index = -1
    if exclude_vertex_group and exclude_vertex_group in obj.vertex_groups:
        exclude_group = obj.vertex_groups[exclude_vertex_group]
        exclude_group_index = exclude_group.index
        print(f"    Excluding vertices in group '{exclude_vertex_group}'")

    vertex_ao = {}
    skipped_count = 0

    for i, vert in enumerate(mesh.vertices):
        # Check if vertex is in excluded group
        if exclude_group_index >= 0:
            is_excluded = any(g.group == exclude_group_index for g in vert.groups)
            if is_excluded:
                skipped_count += 1
                continue

        ao_val = calculate_ao_for_vertex(obj, vert, samples, distance, ao_softness)
        vertex_ao[i] = ao_val

        if i % 100 == 0:
            print(f"    Vertex {i+1}/{len(mesh.vertices)}: AO = {ao_val:.3f}")

    # Convert AO values to Vector format for smoothing
    vertex_ao_colors = {i: Vector((ao_val, ao_val, ao_val)) for i, ao_val in vertex_ao.items()}

    # Apply smoothing if requested
    if smooth_iterations > 0:
        vertex_ao_colors = smooth_vertex_colors(obj, vertex_ao_colors, smooth_iterations, smooth_blend)
        # Update vertex_ao with smoothed values
        vertex_ao = {i: color[0] for i, color in vertex_ao_colors.items()}

    # Apply to vertex colors
    # Always use existing layer, don't create duplicates
    vcol_layer = mesh.vertex_colors[layer_name]

    for poly in mesh.polygons:
        for loop_idx in poly.loop_indices:
            loop = mesh.loops[loop_idx]
            # Only apply color if vertex was baked (not excluded)
            if loop.vertex_index in vertex_ao_colors:
                ao_color = vertex_ao_colors[loop.vertex_index]
                vcol_layer.data[loop_idx].color = (ao_color[0], ao_color[1], ao_color[2], 1.0)

    mesh.update()
    if skipped_count > 0:
        print(f"  ✓ AO baked to '{layer_name}' ({skipped_count} vertices excluded)")
    else:
        print(f"  ✓ AO baked to '{layer_name}'")

    return vertex_ao

def calculate_diffuse_lighting_for_vertex(obj, vertex, vertex_index, lights, energy_scale=1.0, sun_energy_multiplier=15.0, shadow_softness=0.5, overexposure_blend=0.3, black_level=0.01, override_cutoff=False, custom_cutoff=0.0, falloff_type='BLENDER_WINDOWED', falloff_radius=1.0, tone_mapping_mode='STANDARD', eevee_exposure=1.0, tone_curve_strength=1.0, power_exponent=0.5, allow_overbright=False):
    """Calculate diffuse lighting for a vertex"""
    world_pos = obj.matrix_world @ vertex.co
    world_normal = obj.matrix_world.to_3x3() @ vertex.normal
    world_normal.normalize()
    
    accumulated_color = Vector((0.0, 0.0, 0.0))
    
    # Debug flag for specific problematic vertices
    is_debug_vertex = vertex_index in [99, 100, 101, 102]
    
    for light in lights:
        light_data = light.data
        light_pos = light.matrix_world.translation
        
        if is_debug_vertex:
            print(f"    DEBUG V{vertex_index}: Processing light '{light.name}'")
        
        # Calculate direction
        if light_data.type == 'SUN':
            # Sun lights: use forward direction
            # Blender sun lights shine in the direction opposite to where they point
            light_dir = light.matrix_world.to_3x3() @ Vector((0, 0, 1))
            light_dir.normalize()
            distance = 1000.0
        else:
            to_light = light_pos - world_pos
            distance = to_light.length
            if distance < 0.001:
                if is_debug_vertex:
                    print(f"      → SKIPPED: Too close to light (dist={distance:.6f}m)")
                continue
            light_dir = to_light / distance
        
        # Lambertian - calculate BEFORE shadow check
        n_dot_l = max(0.0, world_normal.dot(light_dir))
        
        if is_debug_vertex:
            print(f"      dist={distance:.2f}m, N·L={n_dot_l:.4f}")
        
        if n_dot_l < 0.001:
            if is_debug_vertex:
                print(f"      → SKIPPED: N·L too low (facing away from light)")
            continue
        
        # Light properties
        light_color = Vector(light_data.color[:3])
        energy = light_data.energy * energy_scale
        
        # Apply per-light exposure if available (exposure is in stops, so 2^exposure multiplier)
        if hasattr(light_data, 'exposure') and light_data.exposure != 0:
            exposure_multiplier = 2.0 ** light_data.exposure
            energy *= exposure_multiplier
            if is_debug_vertex:
                print(f"      Per-light exposure={light_data.exposure:.2f} stops (multiplier={exposure_multiplier:.4f})")
        
        # Apply additional multiplier for sun lights
        if light_data.type == 'SUN':
            energy *= sun_energy_multiplier
            if is_debug_vertex:
                print(f"      SUN energy after multiplier: {energy:.2f} (base={light_data.energy:.2f}, scale={energy_scale:.2f}, sun_mult={sun_energy_multiplier:.2f})")
        
        light_type = light_data.type
        
        if is_debug_vertex:
            print(f"      light_type={light_type}, energy={energy:.1f}")
        
        # Attenuation
        if light_type == 'POINT':
            # Check if light has a cutoff distance
            cutoff_distance = None
            
            if override_cutoff:
                # Use custom cutoff from UI
                cutoff_distance = custom_cutoff if custom_cutoff > 0 else None
                if is_debug_vertex:
                    if cutoff_distance:
                        print(f"      using CUSTOM cutoff: {cutoff_distance:.2f}m")
                    else:
                        print(f"      using CUSTOM cutoff: INFINITE (disabled)")
            elif hasattr(light_data, 'cutoff_distance') and light_data.cutoff_distance > 0:
                # Use light's built-in cutoff
                cutoff_distance = light_data.cutoff_distance
                if is_debug_vertex:
                    print(f"      using LIGHT cutoff: {cutoff_distance:.2f}m")
            else:
                if is_debug_vertex:
                    print(f"      cutoff: NONE (infinite)")
            
            # Apply cutoff if set
            if cutoff_distance and distance > cutoff_distance:
                if is_debug_vertex:
                    print(f"      → SKIPPED: Beyond cutoff distance ({distance:.2f}m > {cutoff_distance:.2f}m)")
                continue
            
            # Calculate attenuation based on falloff type
            if falloff_type == 'INVERSE_SQUARE':
                # Pure inverse square: energy / distance²
                # Add small epsilon to prevent division by zero
                attenuation = energy / max(distance * distance, 0.0001)
                if is_debug_vertex:
                    print(f"      falloff: INVERSE_SQUARE, attenuation={attenuation:.6f}")
            elif falloff_type == 'CUSTOM_WINDOWED':
                # Custom windowed: energy / (distance² + radius²)
                attenuation = energy / (distance * distance + falloff_radius * falloff_radius)
                if is_debug_vertex:
                    print(f"      falloff: CUSTOM_WINDOWED (radius={falloff_radius:.2f}), attenuation={attenuation:.6f}")
            else:  # BLENDER_WINDOWED (default)
                # Blender's windowed falloff: energy / (distance² + 1)
                attenuation = energy / (distance * distance + 1.0)
                if is_debug_vertex:
                    print(f"      falloff: BLENDER_WINDOWED, attenuation={attenuation:.6f}")
        elif light_type == 'SUN':
            # Sun lights have no falloff - constant intensity everywhere
            attenuation = energy
            if is_debug_vertex:
                print(f"      SUN light: constant attenuation={attenuation:.6f}")
        elif light_type == 'SPOT':
            light_forward = -light.matrix_world.to_3x3().col[2].normalized()
            spot_dot = (-light_dir).dot(light_forward)
            spot_angle = light_data.spot_size / 2.0
            
            if spot_dot < math.cos(spot_angle):
                if is_debug_vertex:
                    print(f"      → SKIPPED: Outside spot cone")
                continue
            
            blend = light_data.spot_blend
            spot_factor = 1.0
            if blend > 0:
                falloff_angle = spot_angle * (1.0 - blend)
                if spot_dot < math.cos(falloff_angle):
                    angle = math.acos(max(-1.0, min(1.0, spot_dot)))
                    t = (spot_angle - angle) / (spot_angle - falloff_angle)
                    spot_factor = t * t * (3.0 - 2.0 * t)
            
            # Apply same falloff logic for spot lights
            if falloff_type == 'INVERSE_SQUARE':
                attenuation = (energy / max(distance * distance, 0.0001)) * spot_factor
            elif falloff_type == 'CUSTOM_WINDOWED':
                attenuation = (energy / (distance * distance + falloff_radius * falloff_radius)) * spot_factor
            else:  # BLENDER_WINDOWED
                attenuation = (energy / (distance * distance + 1.0)) * spot_factor
        elif light_type == 'AREA':
            # Apply same falloff logic for area lights
            if falloff_type == 'INVERSE_SQUARE':
                attenuation = energy / max(distance * distance, 0.0001)
            elif falloff_type == 'CUSTOM_WINDOWED':
                attenuation = energy / (distance * distance + falloff_radius * falloff_radius)
            else:  # BLENDER_WINDOWED
                attenuation = energy / (distance * distance + 1.0)
        else:  # SUN (fallback, though should be caught above)
            attenuation = energy
        
        # Calculate base contribution BEFORE shadow check
        base_contribution = light_color * n_dot_l * attenuation
        
        if is_debug_vertex:
            print(f"      attenuation={attenuation:.6f}, base_contrib={base_contribution[0]:.6f}")
        
        # Shadow check - this modulates the contribution
        ray_origin = world_pos + world_normal * 0.01
        ray_distance = distance - 0.02 if light_data.type != 'SUN' else 1000.0
        
        ray_result = bpy.context.scene.ray_cast(
            bpy.context.view_layer.depsgraph,
            ray_origin,
            light_dir,
            distance=ray_distance
        )

        # Apply shadow factor to the contribution
        # Check if we hit something AND if it's not hidden
        hit_obj = ray_result[4] if ray_result[0] else None
        is_in_shadow = ray_result[0] and hit_obj and not hit_obj.hide_get()

        if is_in_shadow:
            # In shadow - reduce contribution by shadow_softness
            if is_debug_vertex:
                hit_dist = (ray_result[1] - ray_origin).length
                print(f"      → IN SHADOW: hit {hit_obj.name} at {hit_dist:.2f}m")
            final_contribution = base_contribution * shadow_softness
        else:
            # Not in shadow - full contribution
            if is_debug_vertex:
                if ray_result[0] and hit_obj and hit_obj.hide_get():
                    print(f"      → NOT in shadow (hit hidden object {hit_obj.name})")
                else:
                    print(f"      → NOT in shadow, full contribution")
            final_contribution = base_contribution
        
        accumulated_color += final_contribution
    
    # Apply tone mapping to handle overexposure
    # Calculate luminance for this vertex
    luminance = accumulated_color[0] * 0.2126 + accumulated_color[1] * 0.7152 + accumulated_color[2] * 0.0722
    
    if is_debug_vertex:
        print(f"      accumulated={accumulated_color[0]:.6f}, raw_lum={luminance:.6f}")
    
    # If too dark, just return black (like Eevee does)
    if luminance < black_level:
        if is_debug_vertex:
            print(f"      → BLACK: luminance {luminance:.6f} < black_level {black_level:.6f}")
        # Return black but note that we applied the threshold
        return Vector((0.0, 0.0, 0.0))
    
    # Apply tone mapping based on mode
    if tone_mapping_mode == 'POWER':
        # Simple power curve: output = (input / scale) ^ exponent
        # This gives very smooth, controllable compression
        
        # First normalize by a reasonable scale factor to get values in 0-1+ range
        # Use eevee_exposure as the scale factor
        normalized_lum = luminance / eevee_exposure
        
        if is_debug_vertex:
            print(f"      POWER mode: exposure={eevee_exposure:.2f}, norm_lum={normalized_lum:.6f}, exponent={power_exponent:.2f}")
        
        # Apply power curve
        tone_mapped_lum = pow(normalized_lum, power_exponent)
        
        # Allow overbright if enabled (don't clamp yet)
        if not allow_overbright:
            tone_mapped_lum = min(1.0, tone_mapped_lum)
        
        # Get color direction
        if luminance > 0.001:
            normalized_color = accumulated_color / luminance
        else:
            normalized_color = accumulated_color
        
        final_color = normalized_color * tone_mapped_lum
        
        if is_debug_vertex:
            print(f"      after power curve: lum {tone_mapped_lum:.6f}, color {final_color[0]:.6f}")
    
    elif tone_mapping_mode == 'EEVEE':
        # Eevee-style aggressive tone mapping
        # First apply exposure compensation (scale down high energy lights)
        exposure_adjusted = accumulated_color / eevee_exposure
        exposure_adjusted_lum = exposure_adjusted[0] * 0.2126 + exposure_adjusted[1] * 0.7152 + exposure_adjusted[2] * 0.0722
        
        if is_debug_vertex:
            print(f"      EEVEE mode: exposure={eevee_exposure:.2f}, adjusted_lum={exposure_adjusted_lum:.6f}, curve_strength={tone_curve_strength:.2f}")
        
        # Normalize to get color direction
        if exposure_adjusted_lum > 0.001:
            normalized = exposure_adjusted / exposure_adjusted_lum
        else:
            normalized = exposure_adjusted
        
        # Apply ACES Filmic tone mapping with adjustable strength
        # Lower strength = more gradual (like simple Reinhard)
        # Higher strength = steeper contrast (full ACES)
        
        if tone_curve_strength < 0.99:
            # Blend between simple Reinhard and ACES based on strength
            # Reinhard for gradual falloff
            reinhard_lum = exposure_adjusted_lum / (exposure_adjusted_lum + 1.0)
            
            # ACES for steeper contrast
            a = 2.51
            b = 0.03
            c = 2.43
            d = 0.59
            e = 0.14
            aces_lum = (exposure_adjusted_lum * (a * exposure_adjusted_lum + b)) / (exposure_adjusted_lum * (c * exposure_adjusted_lum + d) + e)
            aces_lum = max(0.0, min(1.0, aces_lum))
            
            # Blend based on tone_curve_strength
            # strength 0.1 = 90% Reinhard, 10% ACES (very gradual)
            # strength 1.0 = 0% Reinhard, 100% ACES (full contrast)
            tone_mapped_lum = reinhard_lum * (1.0 - tone_curve_strength) + aces_lum * tone_curve_strength
        else:
            # Full ACES (strength >= 1.0)
            a = 2.51 * tone_curve_strength
            b = 0.03
            c = 2.43 * tone_curve_strength
            d = 0.59
            e = 0.14
            
            tone_mapped_lum = (exposure_adjusted_lum * (a * exposure_adjusted_lum + b)) / (exposure_adjusted_lum * (c * exposure_adjusted_lum + d) + e)
            tone_mapped_lum = max(0.0, min(1.0, tone_mapped_lum))
        
        # Apply overexposure blend if enabled
        if overexposure_blend > 0.0 and exposure_adjusted_lum > 1.0:
            over_amount = exposure_adjusted_lum - 1.0
            white_blend = min(1.0, over_amount / 3.0) * overexposure_blend
            normalized = normalized * (1.0 - white_blend) + Vector((1.0, 1.0, 1.0)) * white_blend
        
        final_color = normalized * tone_mapped_lum
        
        if is_debug_vertex:
            print(f"      after ACES tonemap: lum {tone_mapped_lum:.6f}, color {final_color[0]:.6f}")
    else:
        # Standard Reinhard tone mapping
        if luminance > 1.0:
            if is_debug_vertex:
                print(f"      → Applying tone mapping (lum={luminance:.4f} > 1.0)")
            
            # Normalize to 0-1 range first
            if luminance > 0.001:
                normalized = accumulated_color / luminance
            else:
                normalized = accumulated_color
            
            # Apply overexposure blend if enabled
            if overexposure_blend > 0.0:
                # Blend towards white based on how overexposed it is
                over_amount = luminance - 1.0
                white_blend = min(1.0, over_amount / 3.0) * overexposure_blend
                normalized = normalized * (1.0 - white_blend) + Vector((1.0, 1.0, 1.0)) * white_blend
            
            # Scale back to reasonable range using Reinhard tone mapping
            # This compresses high values smoothly: lum / (lum + 1)
            tone_mapped_luminance = luminance / (luminance + 1.0)
            final_color = normalized * tone_mapped_luminance
            
            if is_debug_vertex:
                print(f"      after tonemap: lum {tone_mapped_luminance:.6f}, color {final_color[0]:.6f}")
        else:
            # Not overexposed, use as-is
            final_color = accumulated_color
            if is_debug_vertex:
                print(f"      → No tone mapping needed (lum <= 1.0)")
    
    # Gamma adjustment for better appearance
    final_color = Vector((
        min(1.0, final_color[0]) ** 0.9,
        min(1.0, final_color[1]) ** 0.9,
        min(1.0, final_color[2]) ** 0.9
    ))
    
    if is_debug_vertex:
        print(f"      after gamma: {final_color[0]:.6f}")
    
    # Final clamp - but if allow_overbright, we let higher values through more
    if allow_overbright:
        # Soft clamp: allow values above 1.0 but compress them
        # This gives you more "pop" for bright lights
        final_color = Vector((
            min(1.0, final_color[0] / (final_color[0] * 0.3 + 0.7)),
            min(1.0, final_color[1] / (final_color[1] * 0.3 + 0.7)),
            min(1.0, final_color[2] / (final_color[2] * 0.3 + 0.7))
        ))
    else:
        # Hard clamp at 1.0
        final_color = Vector((
            min(1.0, max(0.0, final_color[0])),
            min(1.0, max(0.0, final_color[1])),
            min(1.0, max(0.0, final_color[2]))
        ))
    
    if is_debug_vertex:
        final_lum = final_color[0] * 0.2126 + final_color[1] * 0.7152 + final_color[2] * 0.0722
        print(f"      FINAL: RGB({final_color[0]:.6f}, {final_color[1]:.6f}, {final_color[2]:.6f}), lum={final_lum:.6f}")
    
    return final_color

def smooth_vertex_colors(obj, vertex_colors, iterations=1, blend_factor=0.5):
    """Smooth vertex colors by blending with neighbors"""
    print(f"  Smoothing vertex colors (iterations={iterations}, blend={blend_factor:.2f})...")

    mesh = obj.data
    smoothed_colors = vertex_colors.copy()

    # Build adjacency map
    vertex_neighbors = {i: set() for i in range(len(mesh.vertices))}
    for edge in mesh.edges:
        v1, v2 = edge.vertices
        vertex_neighbors[v1].add(v2)
        vertex_neighbors[v2].add(v1)

    for iteration in range(iterations):
        new_colors = {}

        for vert_idx in range(len(mesh.vertices)):
            if vert_idx not in smoothed_colors:
                continue

            current_color = smoothed_colors[vert_idx]
            neighbors = vertex_neighbors[vert_idx]

            if not neighbors:
                new_colors[vert_idx] = current_color
                continue

            # Average neighbor colors
            neighbor_sum = Vector((0.0, 0.0, 0.0))
            valid_neighbors = 0

            for neighbor_idx in neighbors:
                if neighbor_idx in smoothed_colors:
                    neighbor_sum += smoothed_colors[neighbor_idx]
                    valid_neighbors += 1

            if valid_neighbors > 0:
                neighbor_avg = neighbor_sum / valid_neighbors
                # Blend between current and neighbor average
                blended = current_color * (1.0 - blend_factor) + neighbor_avg * blend_factor
                new_colors[vert_idx] = blended
            else:
                new_colors[vert_idx] = current_color

        smoothed_colors = new_colors
        print(f"    Iteration {iteration + 1}/{iterations} complete")

    print(f"  ✓ Smoothing complete")
    return smoothed_colors

def bake_diffuse_lighting_to_vertex_colors(obj, layer_name="lighting", energy_scale=1.0, sun_energy_multiplier=15.0, shadow_softness=0.5, overexposure_blend=0.3, black_level=0.01, override_cutoff=False, custom_cutoff=0.0, falloff_type='BLENDER_WINDOWED', falloff_radius=1.0, tone_mapping_mode='STANDARD', eevee_exposure=1.0, tone_curve_strength=1.0, power_exponent=0.5, ignore_hidden_lights=True, allow_overbright=False, smooth_iterations=0, smooth_blend=0.5, exclude_vertex_group=""):
    """Bake diffuse lighting to vertex colors with optional smoothing"""
    print(f"  Baking lighting for {obj.name}...")
    print(f"    Object position: {obj.location}")
    print(f"    Black level: {black_level}")
    print(f"    Energy scale: {energy_scale:.2f}")
    print(f"    Sun energy multiplier: {sun_energy_multiplier:.2f}")
    print(f"    Tone mapping: {tone_mapping_mode}")
    if tone_mapping_mode == 'EEVEE':
        print(f"    Eevee exposure: {eevee_exposure:.2f}")
        print(f"    Tone curve strength: {tone_curve_strength:.2f}")
    elif tone_mapping_mode == 'POWER':
        print(f"    Power exposure scale: {eevee_exposure:.2f}")
        print(f"    Power exponent: {power_exponent:.2f}")
    print(f"    Falloff type: {falloff_type}")
    if falloff_type == 'CUSTOM_WINDOWED':
        print(f"    Falloff radius: {falloff_radius:.2f}")
    if override_cutoff:
        if custom_cutoff > 0:
            print(f"    Light cutoff: OVERRIDDEN to {custom_cutoff:.1f}m")
        else:
            print(f"    Light cutoff: OVERRIDDEN to INFINITE")
    else:
        print(f"    Light cutoff: Using light's own settings")

    # Get the exclude vertex group if specified
    exclude_group = None
    exclude_group_index = -1
    if exclude_vertex_group and exclude_vertex_group in obj.vertex_groups:
        exclude_group = obj.vertex_groups[exclude_vertex_group]
        exclude_group_index = exclude_group.index
        print(f"    Excluding vertices in group '{exclude_vertex_group}'")
    
    # Get all lights, optionally filtering out hidden ones
    all_lights = [l for l in bpy.context.scene.objects if l.type == 'LIGHT']
    
    if ignore_hidden_lights:
        lights = [l for l in all_lights if not l.hide_get()]
        hidden_count = len(all_lights) - len(lights)
        print(f"    Found {len(lights)} visible light(s) ({hidden_count} hidden, ignored)")
    else:
        lights = all_lights
        print(f"    Found {len(lights)} light(s) in scene (including hidden)")
    
    for light in lights:
        print(f"      - {light.name} ({light.data.type}): energy={light.data.energy:.1f}")
    
    if not lights:
        print("    Warning: No lights in scene!")
        return {}
    
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    
    # Get the vertex color layer - MUST use obj.data each time
    mesh = obj.data
    vcol_layer = ensure_vertex_color_layer(obj, layer_name)
    
    # Double-check we have the right mesh
    print(f"    Baking to mesh: {mesh.name} (ID: {mesh.as_pointer()})")
    
    vertex_lighting = {}
    
    # Check for TestVertices group for falloff debugging
    test_group = None
    test_vertices_with_dist = []
    if "TestVertices" in obj.vertex_groups:
        test_group = obj.vertex_groups["TestVertices"]
        print(f"\n{'='*60}")
        print(f"  LIGHT FALLOFF DEBUG - TestVertices Group")
        print(f"{'='*60}")
        
        # Collect all test vertices first
        test_vertices = []
        for i, vert in enumerate(mesh.vertices):
            for g in vert.groups:
                if g.group == test_group.index:
                    test_vertices.append((i, vert))
                    break
        
        print(f"  Found {len(test_vertices)} vertices in TestVertices group")
        
        # Find the light (assume first light for now)
        if lights:
            light = lights[0]
            light_pos = light.matrix_world.translation
            print(f"  Light: {light.name} at {light_pos}")
            print(f"  Light energy: {light.data.energy}")
            print(f"  Light type: {light.data.type}")
            print(f"")
            
            # Sort vertices by distance to light
            for i, vert in test_vertices:
                world_pos = obj.matrix_world @ vert.co
                dist = (light_pos - world_pos).length
                test_vertices_with_dist.append((i, vert, world_pos, dist))
            
            test_vertices_with_dist.sort(key=lambda x: x[3])
            
            # Print header
            print(f"  {'Idx':>5} | {'Distance':>10} | {'Attenuation':>12} | {'N·L':>6} | {'Raw Lum':>12} | {'Status':>10}")
            print(f"  {'-'*5}-+-{'-'*10}-+-{'-'*12}-+-{'-'*6}-+-{'-'*12}-+-{'-'*10}")
            
            # Process each test vertex for preview
            for i, vert, world_pos, dist in test_vertices_with_dist:
                world_normal = obj.matrix_world.to_3x3() @ vert.normal
                world_normal.normalize()
                
                # Calculate light direction
                to_light = light_pos - world_pos
                light_dir = to_light / dist if dist > 0.001 else Vector((0,0,1))
                
                # Lambertian
                n_dot_l = max(0.0, world_normal.dot(light_dir))
                
                # Attenuation (current formula)
                energy = light.data.energy * energy_scale
                attenuation = energy / (dist * dist + 1.0)
                
                # Raw contribution
                light_color = Vector(light.data.color[:3])
                raw_contribution = light_color * n_dot_l * attenuation
                raw_lum = raw_contribution[0] * 0.2126 + raw_contribution[1] * 0.7152 + raw_contribution[2] * 0.0722
                
                print(f"  {i:>5} | {dist:>9.2f}m | {attenuation:>12.6f} | {n_dot_l:>6.3f} | {raw_lum:>12.6f} | preview")
        
        print(f"{'='*60}\n")
    
    # Check if there's a "dark" vertex group for debugging
    debug_group = None
    if "dark" in obj.vertex_groups:
        debug_group = obj.vertex_groups["dark"]
        print(f"    Found 'dark' vertex group for debugging")
    
    # For debugging falloff, sample every 10th vertex to see the progression
    debug_every_n = max(1, len(mesh.vertices) // 20)  # Sample ~20 vertices across the mesh

    skipped_count = 0

    for i, vert in enumerate(mesh.vertices):
        # Check if vertex is in excluded group
        if exclude_group_index >= 0:
            is_excluded = any(g.group == exclude_group_index for g in vert.groups)
            if is_excluded:
                skipped_count += 1
                continue

        light_color = calculate_diffuse_lighting_for_vertex(obj, vert, i, lights, energy_scale, sun_energy_multiplier, shadow_softness, overexposure_blend, black_level, override_cutoff, custom_cutoff, falloff_type, falloff_radius, tone_mapping_mode, eevee_exposure, tone_curve_strength, power_exponent, allow_overbright)
        vertex_lighting[i] = light_color
        
        # Debug vertices in "dark" group
        if debug_group:
            for g in vert.groups:
                if g.group == debug_group.index:
                    # This vertex is in the dark group - show detailed info
                    # Recalculate with debug info
                    world_pos = obj.matrix_world @ vert.co
                    world_normal = obj.matrix_world.to_3x3() @ vert.normal
                    world_normal.normalize()
                    
                    print(f"    DEBUG VERTEX {i} (in 'dark' group):")
                    print(f"      Position: {world_pos}")
                    print(f"      Normal: {world_normal}")
                    
                    accumulated_debug = Vector((0.0, 0.0, 0.0))
                    for light in lights:
                        light_pos = light.matrix_world.translation
                        light_data = light.data
                        dist = (light_pos - world_pos).length
                        
                        # Calculate what contribution this light makes
                        to_light = light_pos - world_pos
                        light_dir = to_light / dist if dist > 0.001 else Vector((0,0,1))
                        n_dot_l = max(0.0, world_normal.dot(light_dir))
                        
                        energy = light_data.energy * energy_scale
                        if light_data.type == 'POINT':
                            attenuation = energy / (dist * dist + 1.0)
                        else:
                            attenuation = energy
                        
                        contribution = Vector(light_data.color[:3]) * n_dot_l * attenuation
                        accumulated_debug += contribution
                        
                        print(f"      Light '{light.name}':")
                        print(f"        Distance: {dist:.3f}m")
                        print(f"        Energy: {light_data.energy:.1f}")
                        print(f"        N·L: {n_dot_l:.3f}")
                        print(f"        Attenuation: {attenuation:.6f}")
                        print(f"        Contribution: RGB({contribution[0]:.6f}, {contribution[1]:.6f}, {contribution[2]:.6f})")
                    
                    lum = accumulated_debug[0] * 0.2126 + accumulated_debug[1] * 0.7152 + accumulated_debug[2] * 0.0722
                    print(f"      Raw accumulated: RGB({accumulated_debug[0]:.6f}, {accumulated_debug[1]:.6f}, {accumulated_debug[2]:.6f})")
                    print(f"      Raw luminance: {lum:.6f}")
                    print(f"      Black level threshold: {black_level:.6f}")
                    print(f"      Final color: RGB({light_color[0]:.6f}, {light_color[1]:.6f}, {light_color[2]:.6f})")
                    break
        
        # Sample vertices periodically to show falloff progression
        if i % debug_every_n == 0 and i < len(mesh.vertices) - 1:
            world_pos = obj.matrix_world @ vert.co
            dist_to_light = (lights[0].matrix_world.translation - world_pos).length if lights else 0
            lum = light_color[0] * 0.2126 + light_color[1] * 0.7152 + light_color[2] * 0.0722
            print(f"    Vertex {i}: dist={dist_to_light:.1f}m, luminance={lum:.4f}, RGB({light_color[0]:.3f}, {light_color[1]:.3f}, {light_color[2]:.3f})")
        
        if i % 100 == 0 and i % debug_every_n != 0:
            print(f"    Vertex {i+1}/{len(mesh.vertices)}")
    
    # Apply smoothing if requested
    if smooth_iterations > 0:
        vertex_lighting = smooth_vertex_colors(obj, vertex_lighting, smooth_iterations, smooth_blend)

    # Apply to vertex colors - use fresh reference to be safe
    # Always use existing layer, don't create duplicates
    vcol_layer = mesh.vertex_colors[layer_name]

    for poly in mesh.polygons:
        for loop_idx in poly.loop_indices:
            loop = mesh.loops[loop_idx]
            # Only apply color if vertex was baked (not excluded)
            if loop.vertex_index in vertex_lighting:
                light_color = vertex_lighting[loop.vertex_index]
                vcol_layer.data[loop_idx].color = (light_color[0], light_color[1], light_color[2], 1.0)

    # Force update
    mesh.update()
    mesh.update_tag()

    if skipped_count > 0:
        print(f"  ✓ Lighting baked to '{layer_name}' on mesh {mesh.name} ({skipped_count} vertices excluded)")
    else:
        print(f"  ✓ Lighting baked to '{layer_name}' on mesh {mesh.name}")
    
    # Show final values for test vertices
    if test_group and test_vertices_with_dist:
        print(f"\n{'='*60}")
        print(f"  FINAL VALUES - TestVertices Group")
        print(f"{'='*60}")
        print(f"  {'Idx':>5} | {'Distance':>10} | {'Final Lum':>12} | {'Final RGB':>30}")
        print(f"  {'-'*5}-+-{'-'*10}-+-{'-'*12}-+-{'-'*30}")
        
        for i, vert, world_pos, dist in test_vertices_with_dist:
            if i in vertex_lighting:
                final_color = vertex_lighting[i]
                final_lum = final_color[0] * 0.2126 + final_color[1] * 0.7152 + final_color[2] * 0.0722
                print(f"  {i:>5} | {dist:>9.2f}m | {final_lum:>12.6f} | ({final_color[0]:.4f}, {final_color[1]:.4f}, {final_color[2]:.4f})")
        
        print(f"{'='*60}\n")
    
    return vertex_lighting

def subdivide_at_intersections(obj, vertex_ao):
    """
    Simple intersection-based subdivision: places edge loops at exact intersection points
    with other mesh objects in the scene.
    """
    print(f"  Detecting intersections and creating edge loops...")
    
    bpy.context.view_layer.objects.active = obj
    
    # Get all other mesh objects in the scene
    other_objects = [o for o in bpy.context.scene.objects 
                    if o.type == 'MESH' and o != obj and not o.hide_get()]
    
    if not other_objects:
        print(f"    No other objects to check for intersections")
        return 0
    
    print(f"    Checking {len(other_objects)} other object(s)...")
    
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    
    depsgraph = bpy.context.evaluated_depsgraph_get()
    edges_to_subdivide = {}  # edge -> interpolation factor
    
    for other_obj in other_objects:
        if other_obj.type != 'MESH':
            continue
        
        print(f"      Checking intersection with '{other_obj.name}'...")
        
        # Check each edge for intersection
        for edge in bm.edges:
            if edge in edges_to_subdivide:
                continue  # Already marked for subdivision
            
            v1, v2 = edge.verts
            
            # Transform to world space
            p1_world = obj.matrix_world @ v1.co
            p2_world = obj.matrix_world @ v2.co
            
            # Cast ray along the edge in both directions to find intersection
            edge_dir = (p2_world - p1_world)
            edge_length = edge_dir.length
            
            if edge_length < 0.0001:
                continue
            
            edge_dir.normalize()
            
            # Cast ray from p1 towards p2
            hit = other_obj.ray_cast(
                other_obj.matrix_world.inverted() @ p1_world,
                other_obj.matrix_world.inverted_safe() @ edge_dir,
                distance=edge_length
            )
            
            if hit[0]:  # Intersection found
                # Calculate where along the edge the intersection occurs
                hit_world = other_obj.matrix_world @ hit[1]
                dist_from_v1 = (hit_world - p1_world).length
                t = dist_from_v1 / edge_length
                
                # Only subdivide if intersection is meaningfully inside the edge (not at endpoints)
                if 0.05 < t < 0.95:
                    edges_to_subdivide[edge] = t
                    print(f"        Found intersection on edge at t={t:.3f}")
    
    if not edges_to_subdivide:
        print(f"    No intersections found")
        bm.free()
        bpy.ops.object.mode_set(mode='OBJECT')
        return 0
    
    print(f"    Creating edge loops at {len(edges_to_subdivide)} intersection(s)...")
    
    # Subdivide all marked edges
    result = bmesh.ops.subdivide_edges(
        bm,
        edges=list(edges_to_subdivide.keys()),
        cuts=1,
        use_grid_fill=True
    )
    
    # Update lookup tables
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    
    # Interpolate AO values for new vertices
    new_verts = [v for v in result.get('geom_inner', []) if isinstance(v, bmesh.types.BMVert)]
    
    for new_vert in new_verts:
        connected_old_verts = []
        for edge in new_vert.link_edges:
            other_vert = edge.other_vert(new_vert)
            if other_vert.index in vertex_ao:
                connected_old_verts.append(other_vert)
        
        if len(connected_old_verts) > 0:
            ao_sum = sum(vertex_ao[v.index] for v in connected_old_verts)
            vertex_ao[new_vert.index] = ao_sum / len(connected_old_verts)
        else:
            vertex_ao[new_vert.index] = 0.5
    
    bmesh.update_edit_mesh(obj.data)
    bm.free()
    bpy.ops.object.mode_set(mode='OBJECT')
    
    print(f"  ✓ Created {len(edges_to_subdivide)} edge loop(s) at intersection points")
    return len(edges_to_subdivide)

# ============================================================================
# ADDON UI AND OPERATORS
# ============================================================================

class AOBakerProperties(bpy.types.PropertyGroup):
    ao_samples: bpy.props.IntProperty(
        name="AO Samples",
        description="Number of samples per vertex (more = less noise but slower)",
        default=64,
        min=4,
        max=512
    )
    ao_distance: bpy.props.FloatProperty(name="AO Distance", default=2.0, min=0.1, max=100.0)
    ao_softness: bpy.props.FloatProperty(
        name="AO Softness",
        description="Brightness of occluded areas (0=black shadows, 1=no shadows)",
        default=0.0,
        min=0.0,
        max=1.0
    )
    smooth_ao: bpy.props.BoolProperty(
        name="Smooth AO",
        description="Blend AO values with neighbors for smoother transitions",
        default=True
    )
    smooth_ao_iterations: bpy.props.IntProperty(
        name="AO Smooth Iterations",
        description="Number of smoothing passes for AO",
        default=1,
        min=0,
        max=10
    )
    smooth_ao_blend_factor: bpy.props.FloatProperty(
        name="AO Smooth Blend",
        description="How much to blend AO with neighbors",
        default=0.3,
        min=0.0,
        max=1.0
    )
    lighting_energy_scale: bpy.props.FloatProperty(
        name="Energy Scale",
        description="Global multiplier for all light energy",
        default=1.0,
        min=0.001,
        max=10.0
    )
    sun_energy_multiplier: bpy.props.FloatProperty(
        name="Sun Energy Multiplier",
        description="Additional multiplier specifically for sun lights (applied after Energy Scale)",
        default=15.0,
        min=0.1,
        max=100.0
    )
    allow_overbright: bpy.props.BoolProperty(
        name="Allow Overbright",
        description="Allow values above 1.0 before final clamp (helps with very bright lights like strong suns)",
        default=False
    )
    shadow_softness: bpy.props.FloatProperty(name="Shadow Softness", default=0.3, min=0.0, max=1.0)
    overexposure_blend: bpy.props.FloatProperty(
        name="Overexposure",
        description="How much bright lights blend to white (0=preserve color, 1=blow out to white)",
        default=0.3,
        min=0.0,
        max=1.0
    )
    black_level: bpy.props.FloatProperty(
        name="Black Level",
        description="Luminance threshold below which colors become black (higher=more black areas)",
        default=0.01,
        min=0.0,
        max=0.1
    )
    tone_mapping_mode: bpy.props.EnumProperty(
        name="Tone Mapping",
        description="How to compress bright values",
        items=[
            ('STANDARD', "Standard", "Standard Reinhard tone mapping (lum / lum+1)"),
            ('EEVEE', "Match Eevee", "Aggressive tone mapping to match Eevee viewport appearance"),
            ('POWER', "Power Curve", "Simple power curve (value^exponent) for smooth gradual compression"),
        ],
        default='STANDARD'
    )
    eevee_exposure: bpy.props.FloatProperty(
        name="Eevee Exposure",
        description="Exposure compensation when matching Eevee (lower = darker, matches high-energy lights)",
        default=10.0,
        min=0.01,
        max=10.0
    )
    tone_curve_strength: bpy.props.FloatProperty(
        name="Tone Curve Strength",
        description="How aggressive the tone curve is (lower = more gradual transition, higher = steeper contrast)",
        default=0.1,
        min=0.1,
        max=3.0
    )
    power_curve_exponent: bpy.props.FloatProperty(
        name="Power Exponent",
        description="Exponent for power curve tone mapping (lower = more compression, higher = less compression). 1.0 = no change",
        default=0.5,
        min=0.1,
        max=2.0
    )
    ignore_hidden_lights: bpy.props.BoolProperty(
        name="Ignore Hidden Lights",
        description="Skip lights that are hidden in the viewport",
        default=True
    )
    falloff_type: bpy.props.EnumProperty(
        name="Falloff Type",
        description="Light attenuation falloff formula",
        items=[
            ('INVERSE_SQUARE', "Inverse Square", "Realistic: energy / distance² (harsh falloff)"),
            ('BLENDER_WINDOWED', "Blender Windowed", "energy / (distance² + 1) (very gradual)"),
            ('CUSTOM_WINDOWED', "Custom Windowed", "energy / (distance² + radius²) (adjustable)")
        ],
        default='BLENDER_WINDOWED'
    )
    falloff_radius: bpy.props.FloatProperty(
        name="Falloff Radius",
        description="Radius parameter for custom windowed falloff (smaller = faster falloff)",
        default=1.0,
        min=0.01,
        max=100.0
    )
    override_light_cutoff: bpy.props.BoolProperty(
        name="Override Light Cutoff",
        description="Ignore the light's cutoff distance setting and use custom distance instead",
        default=False
    )
    custom_light_cutoff: bpy.props.FloatProperty(
        name="Custom Cutoff Distance",
        description="Custom cutoff distance for lights when override is enabled (0 = infinite)",
        default=0.0,
        min=0.0,
        max=10000.0
    )
    bake_ao: bpy.props.BoolProperty(name="Bake AO", default=True)
    bake_lighting: bpy.props.BoolProperty(name="Bake Lighting", default=True)
    do_subdivision: bpy.props.BoolProperty(
        name="Subdivide at Intersections",
        description="Create edge loops at exact intersection points with other objects",
        default=False
    )
    smooth_lighting: bpy.props.BoolProperty(
        name="Smooth Lighting",
        description="Blend vertex colors with neighbors for smoother lighting transitions",
        default=True
    )
    smooth_iterations: bpy.props.IntProperty(
        name="Smooth Iterations",
        description="Number of smoothing passes (more = smoother but less detail)",
        default=2,
        min=0,
        max=10
    )
    smooth_blend_factor: bpy.props.FloatProperty(
        name="Smooth Blend",
        description="How much to blend with neighbors (0=no smoothing, 1=full blend)",
        default=0.5,
        min=0.0,
        max=1.0
    )
    exclude_vertex_group: bpy.props.StringProperty(
        name="Exclude Vertex Group",
        description="Name of vertex group to exclude from baking (leave empty to bake all vertices)",
        default=""
    )

class MESH_OT_bake_ao_lighting(bpy.types.Operator):
    """Bake AO and Lighting to Vertex Colors"""
    bl_idname = "mesh.bake_ao_lighting"
    bl_label = "Bake AO & Lighting"
    bl_options = {'REGISTER', 'UNDO'}
    
    def execute(self, context):
        os.system('cls' if os.name == 'nt' else 'clear')
        
        # Get selected meshes
        selected_meshes = [obj for obj in bpy.data.objects if obj.select_get() and obj.type == 'MESH']
        
        if not selected_meshes:
            self.report({'ERROR'}, "Please select at least one mesh object")
            return {'CANCELLED'}
        
        props = context.scene.ao_baker_props
        
        print(f"\n{'='*60}")
        print(f"AO & LIGHTING BAKER")
        print(f"{'='*60}")
        print(f"Processing {len(selected_meshes)} object(s):")
        for i, obj in enumerate(selected_meshes):
            print(f"  [{i+1}] {obj.name} (mesh data: {obj.data.name}, users: {obj.data.users})")
        print(f"{'='*60}\n")
        
        # Check for shared mesh data and warn user
        mesh_data_map = {}
        for obj in selected_meshes:
            if obj.data not in mesh_data_map:
                mesh_data_map[obj.data] = []
            mesh_data_map[obj.data].append(obj)
        
        shared_meshes = {mesh: objs for mesh, objs in mesh_data_map.items() if len(objs) > 1}
        
        if shared_meshes:
            print(f"⚠ SHARED MESH DATA DETECTED:")
            for mesh, objs in shared_meshes.items():
                print(f"  Mesh '{mesh.name}' is shared by:")
                for obj in objs:
                    print(f"    - {obj.name}")
            print(f"  These will be made unique automatically.\n")
        
        # Process each mesh
        for obj_index, obj in enumerate(selected_meshes):
            print(f"\n{'#'*60}")
            print(f"# OBJECT {obj_index + 1} of {len(selected_meshes)}: {obj.name}")
            print(f"{'#'*60}\n")
            
            # Check if mesh is shared with another object
            mesh_users = [o for o in bpy.data.objects if o.data == obj.data]
            if len(mesh_users) > 1:
                print(f"  ⚠ Warning: Mesh '{obj.data.name}' is shared by {len(mesh_users)} objects:")
                for user in mesh_users:
                    print(f"    - {user.name}")
                print(f"  Making mesh data unique for {obj.name}...")
                obj.data = obj.data.copy()
                print(f"  ✓ Mesh data now unique")
            
            # Deselect all and select only current object
            bpy.ops.object.select_all(action='DESELECT')
            obj.select_set(True)
            context.view_layer.objects.active = obj
            context.view_layer.update()
            
            if context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
            
            # Ensure at least 2 UV maps exist
            ensure_minimum_uv_maps(obj, minimum=2)
            
            # Create mask vertex color layers
            create_mask_vertex_color_layers(obj)
            
            # Bake lighting
            if props.bake_lighting:
                bake_diffuse_lighting_to_vertex_colors(
                    obj,
                    layer_name="lighting",
                    energy_scale=props.lighting_energy_scale,
                    sun_energy_multiplier=props.sun_energy_multiplier,
                    shadow_softness=props.shadow_softness,
                    overexposure_blend=props.overexposure_blend,
                    black_level=props.black_level,
                    override_cutoff=props.override_light_cutoff,
                    custom_cutoff=props.custom_light_cutoff,
                    falloff_type=props.falloff_type,
                    falloff_radius=props.falloff_radius,
                    tone_mapping_mode=props.tone_mapping_mode,
                    eevee_exposure=props.eevee_exposure,
                    tone_curve_strength=props.tone_curve_strength,
                    power_exponent=props.power_curve_exponent,
                    ignore_hidden_lights=props.ignore_hidden_lights,
                    allow_overbright=props.allow_overbright,
                    smooth_iterations=props.smooth_iterations if props.smooth_lighting else 0,
                    smooth_blend=props.smooth_blend_factor,
                    exclude_vertex_group=props.exclude_vertex_group
                )
            
            # Bake AO
            vertex_ao = None
            if props.bake_ao:
                vertex_ao = bake_ao_to_vertex_colors(
                    obj,
                    layer_name="ao",
                    samples=props.ao_samples,
                    distance=props.ao_distance,
                    ao_softness=props.ao_softness,
                    smooth_iterations=props.smooth_ao_iterations if props.smooth_ao else 0,
                    smooth_blend=props.smooth_ao_blend_factor,
                    exclude_vertex_group=props.exclude_vertex_group
                )
            
            # Subdivide at intersections
            if props.do_subdivision and vertex_ao:
                subdivide_at_intersections(obj, vertex_ao)
                
                # Re-bake after subdivision
                if props.bake_ao:
                    print("\n  Re-baking AO after subdivision...")
                    bake_ao_to_vertex_colors(
                        obj,
                        layer_name="ao",
                        samples=props.ao_samples,
                        distance=props.ao_distance,
                        ao_softness=props.ao_softness,
                        smooth_iterations=props.smooth_ao_iterations if props.smooth_ao else 0,
                        smooth_blend=props.smooth_ao_blend_factor,
                        exclude_vertex_group=props.exclude_vertex_group
                    )
                
                if props.bake_lighting:
                    print("\n  Re-baking lighting after subdivision...")
                    bake_diffuse_lighting_to_vertex_colors(
                        obj,
                        layer_name="lighting",
                        energy_scale=props.lighting_energy_scale,
                        sun_energy_multiplier=props.sun_energy_multiplier,
                        shadow_softness=props.shadow_softness,
                        overexposure_blend=props.overexposure_blend,
                        black_level=props.black_level,
                        override_cutoff=props.override_light_cutoff,
                        custom_cutoff=props.custom_light_cutoff,
                        falloff_type=props.falloff_type,
                        falloff_radius=props.falloff_radius,
                        tone_mapping_mode=props.tone_mapping_mode,
                        eevee_exposure=props.eevee_exposure,
                        tone_curve_strength=props.tone_curve_strength,
                        power_exponent=props.power_curve_exponent,
                        ignore_hidden_lights=props.ignore_hidden_lights,
                        allow_overbright=props.allow_overbright,
                        smooth_iterations=props.smooth_iterations if props.smooth_lighting else 0,
                        smooth_blend=props.smooth_blend_factor,
                        exclude_vertex_group=props.exclude_vertex_group
                    )
            
            print(f"\n✓ Completed {obj.name}\n")
        
        # Restore selection
        for obj in selected_meshes:
            obj.select_set(True)
        
        print(f"\n{'='*60}")
        print(f"✓ ALL {len(selected_meshes)} OBJECTS COMPLETE!")
        print(f"{'='*60}\n")
        
        self.report({'INFO'}, f"Baking complete for {len(selected_meshes)} object(s)!")
        return {'FINISHED'}

class VIEW3D_PT_ao_baker_panel(bpy.types.Panel):
    """AO Baker Panel"""
    bl_label = "AO & Lighting Baker"
    bl_idname = "VIEW3D_PT_ao_baker"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'AO Baker'
    
    def draw(self, context):
        layout = self.layout
        props = context.scene.ao_baker_props
        
        # Selection info
        selected_meshes = [obj for obj in bpy.data.objects if obj.select_get() and obj.type == 'MESH']
        box = layout.box()
        if selected_meshes:
            box.label(text=f"Selected: {len(selected_meshes)} mesh(es)", icon='OBJECT_DATA')
            if len(selected_meshes) <= 3:
                for obj in selected_meshes:
                    box.label(text=f"  • {obj.name}", icon='MESH_DATA')
            else:
                for obj in selected_meshes[:2]:
                    box.label(text=f"  • {obj.name}", icon='MESH_DATA')
                box.label(text=f"  ... and {len(selected_meshes) - 2} more")
        else:
            box.label(text="No mesh objects selected", icon='ERROR')
        
        layout.separator()
        
        # Options
        box = layout.box()
        box.label(text="Bake Options:", icon='SETTINGS')
        box.prop(props, "bake_ao")
        box.prop(props, "bake_lighting")
        box.prop(props, "do_subdivision")

        # Exclude vertex group option
        box.separator()
        box.label(text="Exclude Vertices:", icon='GROUP_VERTEX')
        box.prop(props, "exclude_vertex_group", text="Vertex Group")
        if props.exclude_vertex_group:
            box.label(text=f"  Excluding: '{props.exclude_vertex_group}'", icon='INFO')
        
        # AO Settings
        if props.bake_ao:
            box = layout.box()
            box.label(text="AO Settings:", icon='SHADING_RENDERED')
            box.prop(props, "ao_samples")
            box.prop(props, "ao_distance")
            box.prop(props, "ao_softness", slider=True)

            # AO Smoothing settings
            box.separator()
            box.label(text="AO Blending:", icon='SMOOTHCURVE')
            box.prop(props, "smooth_ao")
            if props.smooth_ao:
                sub = box.column()
                sub.prop(props, "smooth_ao_iterations")
                sub.prop(props, "smooth_ao_blend_factor", slider=True)
                sub.label(text="  Softens harsh AO transitions", icon='INFO')
        
        # Lighting Settings
        if props.bake_lighting:
            box = layout.box()
            box.label(text="Lighting Settings:", icon='LIGHT')
            box.prop(props, "ignore_hidden_lights")
            box.prop(props, "lighting_energy_scale")
            box.prop(props, "sun_energy_multiplier")
            box.prop(props, "shadow_softness", slider=True)
            box.prop(props, "overexposure_blend", slider=True)
            box.prop(props, "black_level", slider=True)

            # Smoothing settings
            box.separator()
            box.label(text="Color Blending:", icon='SMOOTHCURVE')
            box.prop(props, "smooth_lighting")
            if props.smooth_lighting:
                sub = box.column()
                sub.prop(props, "smooth_iterations")
                sub.prop(props, "smooth_blend_factor", slider=True)
                sub.label(text="  Reduces harsh lighting transitions", icon='INFO')
            
            # Tone mapping
            box.separator()
            box.label(text="Tone Mapping:", icon='IMAGE_RGB')
            box.prop(props, "tone_mapping_mode", text="")
            box.prop(props, "allow_overbright")
            if props.tone_mapping_mode == 'EEVEE':
                sub = box.column()
                sub.prop(props, "eevee_exposure")
                sub.label(text="  Lower = match high-energy lights", icon='INFO')
                sub.prop(props, "tone_curve_strength", slider=True)
                sub.label(text="  Lower = more gradual gradient", icon='INFO')
            elif props.tone_mapping_mode == 'POWER':
                sub = box.column()
                sub.prop(props, "eevee_exposure")
                sub.label(text="  Scale factor for input values", icon='INFO')
                sub.prop(props, "power_curve_exponent", slider=True)
                sub.label(text="  Lower = more compression", icon='INFO')
            
            # Falloff settings
            box.separator()
            box.label(text="Light Falloff:", icon='LIGHT_SUN')
            box.prop(props, "falloff_type", text="")
            if props.falloff_type == 'CUSTOM_WINDOWED':
                sub = box.column()
                sub.prop(props, "falloff_radius")
                sub.label(text="  Smaller = faster falloff", icon='INFO')
            
            # Light cutoff override
            box.separator()
            box.prop(props, "override_light_cutoff")
            if props.override_light_cutoff:
                sub = box.column()
                sub.prop(props, "custom_light_cutoff")
                if props.custom_light_cutoff == 0:
                    sub.label(text="  (0 = infinite range)", icon='INFO')
        

        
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