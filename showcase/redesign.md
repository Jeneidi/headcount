Redesign the page of this app. The client's words: "The design is very bad. Looks very AI generated." The client is right: cream background, blue rounded buttons, stacked rounded cards and a polite bold headline is what every generated page looks like. Throw the look away completely. Keep what the app does.

Only static/index.html, static/style.css and static/app.js change. app.py stays exactly as it is.

# The idea: this is evidence

A renter in an empty apartment is documenting a scene. Everything on the page comes from that world: numbered yellow evidence markers, case files, sealing tape. It must feel like a real tool with a point of view, blunt and confident, never cute.

# Look

- Colours, and no others: evidence yellow #FFD60A, near black #111111, white #FFFFFF, concrete grey #E4E4E1, mid grey #6B6B68, and red #D7261E for a broken seal only. The top of the page is a full-bleed yellow field with black type. The working area is white. No cream, no blue, no gradients, no shadows, no pill shapes, no emoji.
- Square corners everywhere. Structure comes from solid 2px black rules and from alignment, never from floating cards inside cards.
- One typeface: Archivo, a variable font already at /static/fonts/archivo.woff2 (weight 400 to 900, width 62 to 125). Use its width axis for contrast: headlines weight 800 and width 62, uppercase, very large (about 19vw on a phone, up to 150px on a wide screen, line-height 0.86, slightly negative tracking); body width 100 weight 450, 17px; labels and numbers width 75, weight 700. Set tabular numbers for dates and codes.
- The name Roomkeep is a small wordmark. The big headline on the Record tab is GET YOUR DEPOSIT BACK. Under it, one sentence: Photograph the empty rooms. Seal them with today's date. If anyone changes the file later, it shows.
- Hero picture, drawn in inline SVG with presentation attributes only (the security header blocks style attributes): one empty room in one-point perspective, black line work on the yellow field, with three evidence markers standing on its floor, numbered 1, 2, 3. A marker is a folded tent card: a black front face with a large white number. On a phone it sits under the sentence and bleeds off both side edges. On a wide screen it fills the right half of the yellow field, from top to bottom.

# Record

Three numbered steps down one page, each opened by a full-width black rule and a large condensed numeral on the left: 1 THE PLACE, 2 THE ROOMS, 3 THE SEAL.
- Inputs are underlined fields on white with the label above, not boxed. Move in and move out are two halves of one black-outlined bar; the chosen half fills black with white text.
- Photos are large, edge to edge on a phone in two columns with a 2px gap, square crops. Each photo carries its evidence marker in the lower left corner: a yellow tag with a black number, counted across the whole record (1, 2, 3 and on). Its remove button is a plain 44px black square with a white cross in the top right corner.
- The add photos control is a tile in the same grid, the size of a photo, concrete grey, with a large plus sign and the words Add photos.
- Seal is a full-width black bar, 64px tall, yellow text: SEAL THIS RECORD.
- Sealing is the one big moment. Once sealed, a band of sealing tape crosses the step at full width: yellow with black diagonal hazard stripes along its top and bottom edges (a repeating linear gradient is allowed for these stripes only), and in the middle SEALED in very large condensed type with the date and time beneath it. It sweeps in from the left once in about 500ms. With reduced motion it simply appears.

# Check

Headline on the yellow field: IS THE SEAL BROKEN? The file picker is a large drop area with a 2px dashed black outline that also accepts a dropped file.
- Intact: the same tape, whole, with UNBROKEN and the date. Below it the record as a contact sheet: place, move in or out, rooms, notes, numbered photos.
- Altered: the tape is cut. Two halves of the tape pulled slightly apart and tilted a few degrees in opposite directions, with a jagged cut edge (clip-path), and SEAL BROKEN in red below in the very large condensed type, then the plain explanation.
- Not a record file, and server unreachable: a plain message between two black rules, no tape.

# Layout

- Phone, 375 pixels wide: Record and Check are a bar fixed to the bottom, two equal halves, 60px plus the safe area, black, white text, the active half yellow with black text.
- Wide screens from 900px: the two tabs sit at the top right in the yellow field as plain text, the active one underlined with a 4px rule. The yellow field is about 80% of the screen height. The working area uses the full width up to 1200px: the step numeral and title in a left column that stays in place while the step scrolls, the controls in the right column. Never one narrow column in the middle of an empty page.
- No sideways scrolling at 320 pixels. No word may break in the middle.

# Must not change

- What the app does, the record file format, how hashes are made and checked, the plain wording of the messages where this brief does not replace it, the limits, the undo, the not legal advice line, and the note that the date does not show when a photo was taken.
- These ids and what they are: place, move-in, move-out, add-room, rooms, seal, download, new-record, record-status, tab-record, tab-check, check-file, check-status, check-result.
- Keyboard use, visible focus (a 3px black outline with a 3px gap, yellow on black areas), screen reader announcements, 44px touch targets, text contrast of at least 4.5 to 1.
- No inline scripts, no style attributes, no external files. Setting element.style from the script is fine.
