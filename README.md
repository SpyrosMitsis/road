The local authority district filter displays area names but filters STATS19 records by their original codes. [District names](data/district-names.csv) come from the DfT road safety data guide (`local_authority_ons_district`), supplemented with Somerset West and Taunton, Barnsley and Sheffield.
Select **Full screen mode** on the collision map to fill the browser tab. Press **Escape** or select **Exit full screen mode** to return without resetting the map or filters.

Scroll over the map for fine zoom adjustments around the pointer. The **+** and **−** buttons and keys zoom in or out by a factor of 1.25.

The decorative header is drawn from collision counts on a 3 km grid, independently of the interactive map. Run `python scripts/draw_header.py` to regenerate the static SVG after updating the collision data.

On **Who & What**, filter by injured road user or injury outcome. **More options** contains the collision context and a slider showing the 15 most common paths by default. Click a node to highlight its paths; **Reset diagram** restores the 15-path limit without changing the dashboard filters.
