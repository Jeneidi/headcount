Build a web app that helps a renter get their deposit back.

The problem: landlords keep deposits by claiming damage. Renters have phone photos, but a photo on a phone does not show it was not edited or swapped later. The app gives them a dated record of the room that anyone can check afterwards.

What the renter does, on a phone, in the empty apartment:
1. Types the address or a nickname for the place, and picks move in or move out.
2. Adds rooms. For each room adds photos and an optional note.
3. Presses one button to seal the record.
4. Downloads one file, the sealed record, to keep or send to the landlord.
Anyone can later open the same site, choose a sealed record file, and see either that nothing changed since the date it was sealed, or that it was altered.

Privacy rule: photos and notes never leave the phone. The page computes a SHA-256 hash of each photo in the browser and sends only hashes to the server. The server stores nothing.

The server (Python, Flask, one file app.py, standard library plus Flask only):
- GET / serves static/index.html. Other files under static/ are served at /static/...
- POST /api/seal takes JSON {"hashes": ["<64 lowercase hex characters>", ...]} with 1 to 200 hashes. It returns 200 with {"sealed_at": "<UTC time, ISO 8601, ending in Z>", "root": "<64 hex>", "seal": "<64 hex>"}. root is the SHA-256 of the hashes joined by a newline, in the order given. seal is the HMAC-SHA256, in hex, of the text sealed_at + "\n" + root, using the key in the APP_SECRET environment variable.
- POST /api/verify takes JSON {"hashes": [...], "sealed_at": "...", "seal": "..."}. It returns 200 with {"valid": true} or {"valid": false}.
- Malformed input to either endpoint returns 400 with {"error": "<short reason>"}. A body over 64 KB returns 413.
- If APP_SECRET is missing, the app must refuse to start.
- Every response carries the headers Content-Security-Policy: default-src 'self'; img-src 'self' blob: data:, X-Content-Type-Options: nosniff and Referrer-Policy: no-referrer.

The sealed record is one JSON file. It holds the place, move in or move out, each room's name, note and photos (as data URLs, with the original file's hash), sealed_at, root and seal. The hashes sent to the server must cover the notes, names and place too, not only the photos, so changing any of them later breaks the seal. When checking a file, the page must recompute every hash from the file's own contents, never trust a hash written in the file.

The page (static/index.html, static/style.css, static/app.js):
- Plain words a stressed renter understands. No legal promises: say it is a dated record, not legal advice.
- Works on a phone 375 pixels wide and by keyboard. Touch targets at least 44 pixels. On phones, Record and Check are two tabs in a bar fixed at the bottom of the screen, like a phone app. On wide screens they sit at the top.
- Clear states for empty, sealing, sealed, server unreachable, record is intact, record was altered, and not a record file.
- Looks calm and finished, with a warm light background, one strong accent colour and readable type. Give the product a short name.
- No inline scripts or inline styles, because the security header blocks them.

app.py must listen on 0.0.0.0 port 5000 when run as python3 app.py, and expose the Flask object as app.
