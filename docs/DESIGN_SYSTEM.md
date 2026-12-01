# ZERO TV design system

## Product personality
Cinematic, restrained, confident and calm. The reference is the content-first structure of Google TV,
with more consistent spacing, typography and visual restraint. Avoid imitating a specific platform's
branding or assets.

## Visual tokens
- Base background: near-black charcoal (#090A0D).
- Elevated surface: graphite (#151821).
- Raised surface: #20232C.
- Primary text: #F4F5F8.
- Secondary text: #A0A6B3.
- Accent: muted lavender (#B9A2FF), used sparingly.
- Borders: subtle neutral line (#292D37).
- Corners: 14–24 px depending on component scale.
- Motion: 140–220 ms for focus/selection; 220–320 ms for larger transitions.
- Reduced-motion mode: replace spatial transitions with opacity or immediate state changes.

## TV layout
1. Top rail: logo, Home / Apps / Library / Settings, time and connection state.
2. Hero area: one featured item with clear primary action and secondary details.
3. Continue watching: horizontal cards with progress.
4. Apps: compact, reorderable launcher row.
5. Discover: optional recommendation rows; never block direct access to apps.

## Interaction
- Every focusable control has a visible focus state.
- Navigation supports D-pad / keyboard and phone remote.
- Back always has predictable behaviour.
- Avoid hover-only actions.
- Do not use motion to communicate essential state.

## Performance constraints
- Use local SVG/icon assets; avoid remote icon fonts.
- Load poster art lazily and cap decoded image cache.
- Prefer static gradients over animated blur/backdrop-filter.
- Provide a low-memory mode with fewer simultaneous cards and no ambient animation.
- Always preserve a static frame if animation setup fails.
- Target 1080p30; do not assume 4K or 60 fps.

## Day/night theme
Default to dark. An optional schedule can switch between two carefully tuned dark palettes;
a full white theme is optional and should never be forced. Use the device RTC/time zone only after
validating clock availability and user-configurable schedule.
