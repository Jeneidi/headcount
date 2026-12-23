"use strict";

(() => {
  const FORMAT = "roomkeep-1";
  const MB = 1024 * 1024;
  const MAX_PHOTOS = 199;
  const MAX_PHOTO_BYTES = 30 * MB;
  const MAX_TOTAL_BYTES = 250 * MB;
  const MAX_CHECK_BYTES = 350 * MB;
  const MAX_PLACE = 200;
  const MAX_NAME = 100;
  const MAX_NOTE = 5000;
  const TIMEOUT_MS = 15000;
  const HEIC_TYPES = ["image/heic", "image/heif"];
  const PHOTO_TYPES = [
    "image/jpeg", "image/png", "image/webp", "image/gif", "image/avif", ...HEIC_TYPES
  ];
  const HEX64 = /^[0-9a-f]{64}$/;
  const UTC_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;

  const $ = (id) => document.getElementById(id);

  // Builds an element. Text always goes in through textContent.
  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (key === "text") node.textContent = value;
      else node.setAttribute(key, value);
    }
    node.append(...children);
    return node;
  }

  const pause = () => new Promise((resolve) => setTimeout(resolve, 0));

  /* ---------- SHA-256 ---------- */

  const K = new Int32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
  ]);

  function compress(state, w, data, start) {
    let p = start;
    for (let i = 0; i < 16; i++, p += 4) {
      w[i] = (data[p] << 24) | (data[p + 1] << 16) | (data[p + 2] << 8) | data[p + 3];
    }
    for (let i = 16; i < 64; i++) {
      const x = w[i - 15];
      const y = w[i - 2];
      const s0 = ((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3);
      const s1 = ((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
    }
    let a = state[0], b = state[1], c = state[2], d = state[3];
    let e = state[4], f = state[5], g = state[6], h = state[7];
    for (let i = 0; i < 64; i++) {
      const s1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      const t1 = (h + s1 + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0;
      const s0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      const t2 = (s0 + ((a & b) ^ (a & c) ^ (b & c))) | 0;
      h = g; g = f; f = e; e = (d + t1) | 0;
      d = c; c = b; b = a; a = (t1 + t2) | 0;
    }
    state[0] += a; state[1] += b; state[2] += c; state[3] += d;
    state[4] += e; state[5] += f; state[6] += g; state[7] += h;
  }

  // Used on plain http addresses, where browsers do not offer crypto.subtle.
  async function sha256Fallback(bytes) {
    const state = new Int32Array([
      0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
    ]);
    const w = new Int32Array(64);
    const rest = bytes.length % 64;
    const full = bytes.length - rest;
    for (let p = 0; p < full; p += 64) {
      compress(state, w, bytes, p);
      if (p > 0 && p % (4 * MB) === 0) await pause();
    }
    const tail = new Uint8Array(rest < 56 ? 64 : 128);
    tail.set(bytes.subarray(full));
    tail[rest] = 0x80;
    const view = new DataView(tail.buffer);
    view.setUint32(tail.length - 8, Math.floor(bytes.length / 0x20000000));
    view.setUint32(tail.length - 4, (bytes.length << 3) >>> 0);
    for (let p = 0; p < tail.length; p += 64) compress(state, w, tail, p);
    return Array.from(state, (n) => (n >>> 0).toString(16).padStart(8, "0")).join("");
  }

  async function sha256(bytes) {
    if (window.crypto && window.crypto.subtle) {
      const digest = await window.crypto.subtle.digest("SHA-256", bytes);
      return Array.from(new Uint8Array(digest), (n) => n.toString(16).padStart(2, "0")).join("");
    }
    return sha256Fallback(bytes);
  }

  const sha256Text = (text) => sha256(new TextEncoder().encode(text));

  // The text behind the first hash. rooms: [{name, note, types: [...]}]
  function describe(place, move, rooms) {
    return JSON.stringify([FORMAT, place, move, rooms.map((r) => [r.name, r.note, r.types])]);
  }

  /* ---------- Shared helpers ---------- */

  async function post(url, body, signal) {
    const control = new AbortController();
    const stop = () => control.abort();
    const timer = setTimeout(stop, TIMEOUT_MS);
    if (signal) {
      if (signal.aborted) stop();
      else signal.addEventListener("abort", stop);
    }
    try {
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        cache: "no-store",
        signal: control.signal
      });
      const data = await response.json().catch(() => null);
      return { status: response.status, data };
    } finally {
      clearTimeout(timer);
      if (signal) signal.removeEventListener("abort", stop);
    }
  }

  function readableDate(utc) {
    return new Date(utc).toLocaleString("en", {
      year: "numeric", month: "long", day: "numeric",
      hour: "numeric", minute: "2-digit", timeZoneName: "short"
    });
  }

  // A whole strip of sealing tape carrying one word and the date.
  function wholeTape(word, date) {
    return el("div", { class: "tape" },
      el("p", { class: "status-title tape-word", tabindex: "-1", text: word }),
      el("p", { class: "status-date", text: date }));
  }

  // The same strip cut in two. Decoration only: the words follow below it.
  function cutTape() {
    const half = (side) => el("div", { class: `tape ${side}` },
      el("p", { class: "tape-word", text: "Sealed" }));
    return el("div", { class: "cut", "aria-hidden": "true" }, half("half-left"), half("half-right"));
  }

  // Redraws a status box only when it says something new, so that screen
  // readers are not interrupted on every key press.
  // tape: "" for a plain message, "whole" or "cut" for sealing tape with a word.
  function showStatus(box, state, title, { date = "", text = "", problems = [], tape = "", word = "" } = {}) {
    const key = JSON.stringify([state, title, date, text, problems.map((p) => p.text)]);
    if (box.statusKey === key) return;
    box.statusKey = key;
    box.dataset.state = state;
    box.classList.toggle("has-tape", Boolean(tape));

    const nodes = [];
    const body = el("div", { class: "status-body" });
    if (tape === "whole") {
      nodes.push(wholeTape(word, date));
    } else if (tape === "cut") {
      nodes.push(cutTape(), el("p", { class: "status-title broken", tabindex: "-1", text: word }));
    } else {
      nodes.push(el("p", { class: "status-title", tabindex: "-1", text: title }));
    }
    if (tape) body.append(el("p", { class: "status-subtitle", text: title }));
    if (text) body.append(el("p", { class: "status-text", text }));
    if (problems.length) {
      body.append(el("ul", {}, ...problems.map((problem) => {
        if (!problem.target) return el("li", { class: "problem", text: problem.text });
        const jump = el("button", { type: "button", class: "problem", text: problem.text });
        jump.addEventListener("click", () => {
          problem.target.focus();
          problem.target.scrollIntoView({ block: "center" });
        });
        return el("li", {}, jump);
      })));
    }
    box.replaceChildren(...nodes, body);
  }

  /* ---------- Tabs ---------- */

  const tabs = [$("tab-record"), $("tab-check")];

  function selectTab(tab) {
    for (const other of tabs) {
      const selected = other === tab;
      other.setAttribute("aria-selected", String(selected));
      other.tabIndex = selected ? 0 : -1;
      $(other.getAttribute("aria-controls")).hidden = !selected;
    }
    window.scrollTo(0, 0);
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => selectTab(tab));
    tab.addEventListener("keydown", (event) => {
      let next;
      if (event.key === "ArrowRight" || event.key === "ArrowLeft") next = tabs[1 - index];
      else if (event.key === "Home") next = tabs[0];
      else if (event.key === "End") next = tabs[1];
      else return;
      event.preventDefault();
      selectTab(next);
      next.focus();
    });
  });

  /* ---------- Record: draft ---------- */

  const placeInput = $("place");
  const moveInputs = [$("move-in"), $("move-out")];
  const roomsBox = $("rooms");
  const recordStatus = $("record-status");
  const sealButton = $("seal");
  const downloadButton = $("download");
  const downloadNote = $("download-note");
  const newRecordButton = $("new-record");

  let rooms = [];
  let nextId = 1;
  let sealing = false;
  let sealed = null;            // { blob, filename, sealed_at } once sealed
  let downloaded = false;
  let changedAfterSeal = false;
  let showProblems = false;
  let pendingBatches = 0;
  let photoQueue = Promise.resolve();
  let removedRoom = null;       // { room, index } while Undo is offered

  const chosenMove = () => {
    const input = moveInputs.find((i) => i.checked);
    return input ? input.value : "";
  };

  function totals() {
    let count = 0;
    let bytes = 0;
    for (const room of rooms) {
      count += room.photos.length;
      for (const photo of room.photos) bytes += photo.blob.size;
    }
    return { count, bytes };
  }

  function findProblems() {
    const problems = [];
    const add = (text, target) => problems.push({ text, target });
    const tooLong = (what, input, limit) => {
      if (input.value.length > limit) {
        add(`${what} is too long. It has ${input.value.length.toLocaleString("en")} characters and the limit is ${limit.toLocaleString("en")}.`, input);
      }
    };

    if (!placeInput.value.trim()) add("Type the address or a nickname for the place.", placeInput);
    tooLong("The address or nickname", placeInput, MAX_PLACE);
    if (!chosenMove()) add("Choose move in or move out.", moveInputs[0]);
    if (!rooms.length) add("Add at least one room.", $("add-room"));
    rooms.forEach((room, i) => {
      const label = `Room ${i + 1}`;
      if (!room.name.value.trim()) add(`${label} needs a name.`, room.name);
      tooLong(`${label}: the name`, room.name, MAX_NAME);
      if (!room.photos.length && !room.adding) add(`${label} needs at least one photo.`, room.picker);
      tooLong(`${label}: the note`, room.note, MAX_NOTE);
    });
    const { count, bytes } = totals();
    if (count > MAX_PHOTOS) {
      add(`There are ${count} photos. A record can hold ${MAX_PHOTOS}. Remove some and put them in a second record.`);
    }
    if (bytes > MAX_TOTAL_BYTES) {
      add("The photos add up to more than 250 MB. Remove some and put them in a second record.");
    }
    if (pendingBatches) add("Photos are still being added. Wait a moment, then seal.");
    return problems;
  }

  // Brings the status box and buttons in line with the draft.
  function refresh() {
    if (sealing) return;
    $("empty-rooms").hidden = rooms.length > 0;
    $("step-seal").classList.toggle("is-sealed", Boolean(sealed));
    sealButton.hidden = Boolean(sealed);
    downloadButton.hidden = !sealed;
    newRecordButton.hidden = !(sealed && downloaded);
    if (!sealed) downloadNote.textContent = "";

    const problems = showProblems ? findProblems() : [];
    if (!problems.length) showProblems = false;
    const targets = new Set(problems.map((p) => p.target));
    for (const input of [placeInput, ...rooms.flatMap((r) => [r.name, r.note])]) {
      if (targets.has(input)) input.setAttribute("aria-invalid", "true");
      else input.removeAttribute("aria-invalid");
    }

    if (sealed) {
      showStatus(recordStatus, "sealed", "Your record is sealed", {
        tape: "whole",
        word: "Sealed",
        date: readableDate(sealed.sealed_at),
        text: "Download the file now and keep it safe. This site does not keep a copy. If you change anything here, you will need to seal again."
      });
      return;
    }
    const state = rooms.length ? "editing" : "empty";
    if (problems.length) {
      showStatus(recordStatus, state, "Before you can seal", { problems });
    } else if (changedAfterSeal) {
      showStatus(recordStatus, state, "Changed since you sealed it", {
        text: "Seal again to get a file with your changes. A file you already downloaded is still sealed as it was."
      });
    } else if (state === "empty") {
      showStatus(recordStatus, state, "Nothing to seal yet", {
        text: "Fill in the place, then add your first room."
      });
    } else {
      showStatus(recordStatus, state, "Not sealed yet", {
        text: "When every room has a name and photos, seal the record."
      });
    }
  }

  // Call after any real change to the draft.
  function draftChanged() {
    if (sealed) {
      sealed = null;
      downloaded = false;
      changedAfterSeal = true;
    }
    refresh();
  }

  // Evidence numbers run across the whole record, not per room.
  function numberPhotos() {
    let number = 0;
    for (const room of rooms) {
      for (const photo of room.photos) {
        number++;
        photo.tag.textContent = String(number);
        photo.removeButton.setAttribute("aria-label", `Remove photo ${number}`);
        if (photo.url) photo.picture.setAttribute("alt", `Photo ${number}`);
        else photo.picture.textContent = `Photo ${number} added. No preview here.`;
      }
    }
  }

  function renumberRooms() {
    rooms.forEach((room, i) => {
      room.heading.textContent = `Room ${i + 1}`;
      room.removeButton.setAttribute("aria-label", `Remove room ${i + 1}`);
    });
    numberPhotos();
  }

  function addRoom() {
    const id = nextId++;
    const room = { photos: [], adding: 0, removed: false };
    room.heading = el("h3", { id: `room-${id}` });
    room.removeButton = el("button", { type: "button", class: "text-button", text: "Remove" });
    room.name = el("input", {
      type: "text", id: `name-${id}`, class: "room-name", dir: "auto", autocomplete: "off"
    });
    room.note = el("textarea", { id: `note-${id}`, class: "room-note", dir: "auto", rows: "3" });
    room.picker = el("input", {
      type: "file", class: "room-photos", multiple: "",
      accept: "image/*,image/heic,image/heif,.heic,.heif"
    });
    // The add tile is always the last item in the photo grid.
    room.addTile = el("li", {},
      el("label", { class: "add-tile" }, room.picker,
        el("span", { class: "add-face" },
          el("span", { class: "plus", "aria-hidden": "true" }),
          el("span", { class: "add-text", text: "Add photos" }))));
    room.thumbs = el("ul", { class: "thumbs", "aria-label": "Photos in this room" }, room.addTile);
    room.message = el("p", { class: "room-message", role: "status" });
    room.element = el("div", { class: "room", role: "group", "aria-labelledby": `room-${id}` },
      el("div", { class: "room-head" }, room.heading, room.removeButton),
      el("div", { class: "field" },
        el("label", { for: `name-${id}`, text: "Room name, such as kitchen" }), room.name),
      el("div", { class: "field" }, room.thumbs, room.message),
      el("div", { class: "field" },
        el("label", { for: `note-${id}`, text: "Note (optional)" }), room.note)
    );

    room.name.addEventListener("input", draftChanged);
    room.note.addEventListener("input", draftChanged);
    room.removeButton.addEventListener("click", () => removeRoom(room));
    room.picker.addEventListener("change", () => {
      const files = Array.from(room.picker.files);
      room.picker.value = "";
      if (files.length) queuePhotos(room, files);
    });

    rooms.push(room);
    roomsBox.append(room.element);
    renumberRooms();
    draftChanged();
    room.name.focus();
  }

  function freeRoom(room) {
    for (const photo of room.photos) if (photo.url) URL.revokeObjectURL(photo.url);
  }

  function forgetRemovedRoom() {
    if (removedRoom) freeRoom(removedRoom.room);
    removedRoom = null;
    $("undo").hidden = true;
    $("undo-text").textContent = "";
  }

  function removeRoom(room) {
    forgetRemovedRoom();
    const index = rooms.indexOf(room);
    room.removed = true;
    rooms.splice(index, 1);
    room.element.remove();
    renumberRooms();
    if (room.photos.length || room.name.value || room.note.value) {
      removedRoom = { room, index };
      $("undo").hidden = false;
      $("undo-text").textContent = `Room ${index + 1} removed.`;
      $("undo-button").focus();
    } else {
      $("add-room").focus();
    }
    draftChanged();
  }

  $("undo-button").addEventListener("click", () => {
    if (!removedRoom) return;
    const { room, index } = removedRoom;
    removedRoom = null;
    forgetRemovedRoom();
    room.removed = false;
    const at = Math.min(index, rooms.length);
    roomsBox.insertBefore(room.element, roomsBox.children[at] || null);
    rooms.splice(at, 0, room);
    renumberRooms();
    draftChanged();
    room.name.focus();
  });

  /* ---------- Record: photos ---------- */

  function photoType(file) {
    const type = file.type.toLowerCase();
    if (type === "image/jpg") return "image/jpeg";
    if (PHOTO_TYPES.includes(type)) return type;
    if (!type) {
      const match = /\.(heic|heif)$/i.exec(file.name);
      if (match) return `image/${match[1].toLowerCase()}`;
    }
    return "";
  }

  // Returns a small preview URL, or null if the browser cannot show the photo.
  // Only the preview is shrunk. The record keeps the original bytes.
  async function makePreview(blob) {
    const original = URL.createObjectURL(blob);
    const img = new Image();
    const loaded = await new Promise((resolve) => {
      img.onload = () => resolve(img.naturalWidth > 0);
      img.onerror = () => resolve(false);
      img.src = original;
    });
    if (!loaded) {
      URL.revokeObjectURL(original);
      return null;
    }
    try {
      const scale = Math.min(1, 640 / Math.min(img.naturalWidth, img.naturalHeight));
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.min(1440, Math.round(img.naturalWidth * scale)));
      canvas.height = Math.max(1, Math.min(1440, Math.round(img.naturalHeight * scale)));
      const context = canvas.getContext("2d");
      context.fillStyle = "#fff";
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.drawImage(img, 0, 0, canvas.width, canvas.height);
      const small = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.8));
      if (small) {
        URL.revokeObjectURL(original);
        return URL.createObjectURL(small);
      }
    } catch (error) {
      // Fall through and show the original instead.
    }
    return original;
  }

  function looksLikeHeic(bytes) {
    return bytes.length > 12 && String.fromCharCode(...bytes.subarray(4, 8)) === "ftyp";
  }

  // Builds the grid item for a photo. numberPhotos() fills in its number.
  function buildPhotoItem(room, photo) {
    photo.picture = photo.url
      ? el("img", { src: photo.url, alt: "" })
      : el("p", { class: "no-preview" });
    photo.tag = el("span", { class: "photo-tag", "aria-hidden": "true" });
    photo.removeButton = el("button", { type: "button", class: "remove-photo" });
    photo.removeButton.addEventListener("click", () => removePhoto(room, photo));
    photo.element = el("li", {}, photo.picture, photo.tag, photo.removeButton);
  }

  function removePhoto(room, photo) {
    const index = room.photos.indexOf(photo);
    if (index < 0) return;
    room.photos.splice(index, 1);
    photo.element.remove();
    if (photo.url) URL.revokeObjectURL(photo.url);
    numberPhotos();
    draftChanged();
    const next = room.photos[Math.min(index, room.photos.length - 1)];
    (next ? next.removeButton : room.picker).focus();
  }

  // Adds one photo. Returns a message if it was refused, otherwise "".
  async function addPhoto(room, file) {
    const type = photoType(file);
    const refused = `${file.name} was not added. It is not a photo this page can use.`;
    if (!type || file.size === 0) return refused;
    if (file.size > MAX_PHOTO_BYTES) return `${file.name} was not added. It is larger than 30 MB.`;
    if (totals().bytes + file.size > MAX_TOTAL_BYTES) {
      return `${file.name} was not added. A record can hold 250 MB of photos. Put the rest in a second record.`;
    }
    let bytes;
    try {
      bytes = new Uint8Array(await file.arrayBuffer());
    } catch (error) {
      return `${file.name} was not added. It could not be read. Try choosing it again.`;
    }
    const blob = new Blob([bytes], { type });
    const url = await makePreview(blob);
    if (!url && !(HEIC_TYPES.includes(type) && looksLikeHeic(bytes))) return refused;
    const hash = await sha256(bytes);
    if (room.removed) {
      if (url) URL.revokeObjectURL(url);
      return "";
    }
    const photo = { blob, type, hash, url };
    buildPhotoItem(room, photo);
    room.photos.push(photo);
    room.addTile.before(photo.element);
    numberPhotos();
    draftChanged();
    return "";
  }

  function queuePhotos(room, files) {
    pendingBatches++;
    room.adding++;
    photoQueue = photoQueue.then(async () => {
      const messages = [];
      try {
        for (let i = 0; i < files.length && !room.removed; i++) {
          if (totals().count >= MAX_PHOTOS) {
            const left = files.length - i;
            messages.push(`A record can hold ${MAX_PHOTOS} photos. ${left} ${left === 1 ? "photo was" : "photos were"} not added. Put the rest in a second record.`);
            break;
          }
          room.message.textContent = files.length === 1
            ? "Adding photo…"
            : `Adding photo ${i + 1} of ${files.length}…`;
          const message = await addPhoto(room, files[i]);
          if (message) messages.push(message);
        }
      } catch (error) {
        messages.push("Some photos could not be added. Try adding fewer at a time.");
      } finally {
        room.message.textContent = messages.join("\n");
        pendingBatches--;
        room.adding--;
        refresh();
      }
    });
  }

  /* ---------- Record: seal and download ---------- */

  function toBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(",") + 1));
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(blob);
    });
  }

  // Everything in the file up to the end of "rooms", built one photo at a time.
  async function buildFileStart(snapshot) {
    const parts = [
      `{"format":${JSON.stringify(FORMAT)},"place":${JSON.stringify(snapshot.place)},"move":${JSON.stringify(snapshot.move)},"rooms":[`
    ];
    for (const [r, room] of snapshot.rooms.entries()) {
      parts.push(`${r ? "," : ""}{"name":${JSON.stringify(room.name)},"note":${JSON.stringify(room.note)},"photos":[`);
      for (const [p, photo] of room.photos.entries()) {
        parts.push(new Blob([
          `${p ? "," : ""}{"data":"data:${photo.type};base64,`,
          await toBase64(photo.blob),
          `","hash":"${photo.hash}"}`
        ]));
      }
      parts.push("]}");
    }
    parts.push("]");
    return parts;
  }

  function setSealing(on) {
    sealing = on;
    $("draft").disabled = on;
    sealButton.setAttribute("aria-disabled", String(on));
    sealButton.textContent = on ? "Sealing…" : "Seal this record";
  }

  function revealRecordStatus() {
    recordStatus.scrollIntoView({ block: "nearest" });
  }

  // Plays the tape once. The class goes away afterwards, so that coming back
  // from the Check tab does not play it again.
  function sweepTape() {
    const tape = recordStatus.querySelector(".tape");
    if (!tape) return;
    tape.classList.add("sweep");
    const done = () => tape.classList.remove("sweep");
    tape.addEventListener("animationend", done, { once: true });
    setTimeout(done, 1000);
  }

  async function seal() {
    if (sealing || sealed) return;
    showProblems = true;
    refresh();
    if (showProblems) {
      revealRecordStatus();
      return;
    }

    const snapshot = {
      place: placeInput.value,
      move: chosenMove(),
      rooms: rooms.map((room) => ({
        name: room.name.value,
        note: room.note.value,
        photos: room.photos.slice(),
        types: room.photos.map((photo) => photo.type)
      }))
    };
    setSealing(true);
    showStatus(recordStatus, "sealing", "Sealing your record…", {
      text: "Keep this page open. This can take a moment with many photos."
    });
    revealRecordStatus();

    let parts, hashes, root;
    try {
      parts = await buildFileStart(snapshot);
      hashes = [
        await sha256Text(describe(snapshot.place, snapshot.move, snapshot.rooms)),
        ...snapshot.rooms.flatMap((room) => room.photos.map((photo) => photo.hash))
      ];
      root = await sha256Text(hashes.join("\n"));
    } catch (error) {
      setSealing(false);
      showStatus(recordStatus, "editing", "The file could not be prepared", {
        text: "This device may be short of memory. Nothing you entered was lost. Close other apps and try again, or remove some photos and put them in a second record."
      });
      revealRecordStatus();
      return;
    }

    try {
      const { status, data } = await post("/api/seal", { hashes });
      if (status !== 200 || !data || data.root !== root ||
          !UTC_TIME.test(data.sealed_at) || !HEX64.test(data.seal)) {
        throw new Error("Unexpected answer from the server");
      }
      parts.push(`,"sealed_at":"${data.sealed_at}","root":"${root}","seal":"${data.seal}"}`);
      sealed = {
        blob: new Blob(parts, { type: "application/json" }),
        filename: `roomkeep-${snapshot.move}-${data.sealed_at.slice(0, 10)}.json`,
        sealed_at: data.sealed_at
      };
      downloaded = false;
      changedAfterSeal = false;
      setSealing(false);
      refresh();
      sweepTape();
      recordStatus.querySelector(".status-title").focus({ preventScroll: true });
    } catch (error) {
      setSealing(false);
      showStatus(recordStatus, "unreachable", "Could not reach the server", {
        text: "Your record is not sealed yet. Everything you entered is still here. Check your connection, then press Seal this record again."
      });
    }
    revealRecordStatus();
  }

  function download() {
    if (!sealed) return;
    const url = URL.createObjectURL(sealed.blob);
    const link = el("a", { href: url, download: sealed.filename, hidden: "" });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    downloaded = true;
    downloadNote.textContent = `Look for ${sealed.filename} in your downloads. Open the Check tab and choose it to make sure it saved properly.`;
    refresh();
  }

  function startNewRecord() {
    forgetRemovedRoom();
    rooms.forEach((room) => {
      room.removed = true;
      freeRoom(room);
    });
    rooms = [];
    roomsBox.replaceChildren();
    placeInput.value = "";
    moveInputs.forEach((input) => { input.checked = false; });
    sealed = null;
    downloaded = false;
    changedAfterSeal = false;
    showProblems = false;
    refresh();
    window.scrollTo(0, 0);
    placeInput.focus();
  }

  placeInput.addEventListener("input", draftChanged);
  moveInputs.forEach((input) => input.addEventListener("change", draftChanged));
  $("add-room").addEventListener("click", addRoom);
  sealButton.addEventListener("click", seal);
  downloadButton.addEventListener("click", download);
  newRecordButton.addEventListener("click", startNewRecord);

  // Photos live only in this page, so warn before they are lost.
  window.addEventListener("beforeunload", (event) => {
    if (rooms.length && !(sealed && downloaded)) {
      event.preventDefault();
      event.returnValue = "";
    }
  });

  /* ---------- Check ---------- */

  const checkInput = $("check-file");
  const checkStatus = $("check-status");
  const checkResult = $("check-result");
  const checkRetry = $("check-retry");
  const dropArea = $("drop");

  let checkRun = 0;
  let checkControl = null;
  let checkUrls = [];
  let lastCheckFile = null;

  const isObject = (v) => typeof v === "object" && v !== null && !Array.isArray(v);
  const hasKeys = (v, keys) =>
    isObject(v) && keys.every((key) => Object.prototype.hasOwnProperty.call(v, key));
  const hasExtraKeys = (v, keys) => Object.keys(v).length !== keys.length;

  const RECORD_KEYS = ["format", "place", "move", "rooms", "sealed_at", "root", "seal"];
  const ROOM_KEYS = ["name", "note", "photos"];
  const PHOTO_KEYS = ["data", "hash"];

  function isRecord(r) {
    return hasKeys(r, RECORD_KEYS) && r.format === FORMAT &&
      typeof r.place === "string" && typeof r.move === "string" && Array.isArray(r.rooms) &&
      r.rooms.every((room) => hasKeys(room, ROOM_KEYS) &&
        typeof room.name === "string" && typeof room.note === "string" &&
        Array.isArray(room.photos) &&
        room.photos.every((photo) => hasKeys(photo, PHOTO_KEYS) &&
          typeof photo.data === "string" && typeof photo.hash === "string"));
  }

  // Returns { type, bytes, exact }. bytes is null when the data cannot be decoded.
  function decodePhoto(data) {
    const comma = data.indexOf(",");
    const header = comma > 0 && comma < 100
      ? /^data:([a-z0-9.+\/-]+);base64$/.exec(data.slice(0, comma))
      : null;
    if (!header) return { type: "", bytes: null, exact: false };
    const base64 = data.slice(comma + 1);
    let binary;
    try {
      binary = atob(base64);
    } catch (error) {
      if (error.name !== "InvalidCharacterError") throw error;
      return { type: header[1], bytes: null, exact: false };
    }
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    return { type: header[1], bytes, exact: btoa(binary) === base64 };
  }

  // Recomputes every hash from the file's own contents.
  // Returns null if a newer check has started.
  async function recompute(record, isStale) {
    let fault = hasExtraKeys(record, RECORD_KEYS) || !["in", "out"].includes(record.move);
    const photoHashes = [];
    const checkedRooms = [];
    for (const room of record.rooms) {
      if (hasExtraKeys(room, ROOM_KEYS)) fault = true;
      const checked = { name: room.name, note: room.note, types: [], blobs: [] };
      for (const photo of room.photos) {
        const { type, bytes, exact } = decodePhoto(photo.data);
        const hash = bytes ? await sha256(bytes) : await sha256Text(photo.data);
        if (!exact || !PHOTO_TYPES.includes(type) || hash !== photo.hash ||
            hasExtraKeys(photo, PHOTO_KEYS)) {
          fault = true;
        }
        photoHashes.push(hash);
        checked.types.push(type);
        if (!fault) checked.blobs.push(new Blob([bytes], { type }));
        photo.data = "";
        await pause();
        if (isStale()) return null;
      }
      checkedRooms.push(checked);
    }
    const hashes = [
      await sha256Text(describe(record.place, record.move, checkedRooms)),
      ...photoHashes
    ];
    if (await sha256Text(hashes.join("\n")) !== record.root) fault = true;
    return isStale() ? null : { fault, hashes, rooms: checkedRooms };
  }

  function clearCheckResult() {
    checkUrls.forEach((url) => URL.revokeObjectURL(url));
    checkUrls = [];
    checkResult.replaceChildren();
    checkResult.hidden = true;
    checkRetry.hidden = true;
  }

  function revealCheckStatus() {
    checkStatus.scrollIntoView({ block: "start" });
  }

  // The record as a contact sheet, with the same photo numbers as when it was made.
  function drawCheckedRecord(record, checkedRooms) {
    const head = el("div", { class: "checked-head" },
      el("h2", { class: "checked-place", dir: "auto", text: record.place }),
      el("p", { class: "checked-move", text: record.move === "in" ? "Move in" : "Move out" }));
    const list = el("div", { class: "checked-rooms" });
    let count = 0;
    for (const room of checkedRooms) {
      const photos = room.blobs.map((blob) => {
        const number = ++count;
        const url = URL.createObjectURL(blob);
        checkUrls.push(url);
        const img = el("img", { alt: `Photo ${number}, ${room.name}` });
        img.addEventListener("error", () => {
          img.replaceWith(el("p", {
            class: "no-preview",
            text: `Photo ${number} is in the record, but this browser cannot show it.`
          }));
        });
        img.src = url;
        return el("li", {}, img,
          el("span", { class: "photo-tag", "aria-hidden": "true", text: String(number) }));
      });
      const section = el("section", { class: "checked-room" },
        el("h3", { dir: "auto", text: room.name }));
      if (room.note) section.append(el("p", { class: "checked-note", dir: "auto", text: room.note }));
      section.append(el("ul", { class: "checked-photos" }, ...photos));
      list.append(section);
    }
    checkResult.replaceChildren(head, list);
    checkResult.hidden = false;
  }

  function showNotRecord(text) {
    showStatus(checkStatus, "notrecord", "This is not a record file", { text });
    revealCheckStatus();
  }

  async function runCheck(file) {
    const run = ++checkRun;
    const isStale = () => run !== checkRun;
    if (checkControl) checkControl.abort();
    checkControl = new AbortController();
    const signal = checkControl.signal;
    lastCheckFile = file;
    clearCheckResult();
    showStatus(checkStatus, "checking", "Checking the file…", { text: file.name });
    revealCheckStatus();

    if (file.size > MAX_CHECK_BYTES) {
      showNotRecord("This file is too large to check. Roomkeep records are smaller than 350 MB.");
      return;
    }

    let text;
    try {
      text = await file.text();
    } catch (error) {
      if (!isStale()) showNotRecord("The file could not be read on this device. Try choosing it again, or use a computer.");
      return;
    }
    if (isStale()) return;

    let record = null;
    try {
      record = JSON.parse(text);
    } catch (error) {
      // Not JSON, so not a record. Handled just below.
    }
    text = "";
    if (!isRecord(record)) {
      showNotRecord("Choose the .json file that was downloaded from Roomkeep after sealing.");
      return;
    }

    let result;
    try {
      result = await recompute(record, isStale);
    } catch (error) {
      if (!isStale()) showNotRecord("The file could not be checked on this device. It may be short of memory. Try again on a computer.");
      return;
    }
    if (!result) return;

    const short = (value) => (typeof value === "string" && value.length <= 64 ? value : "");
    let answer = null;
    try {
      answer = await post("/api/verify", {
        hashes: result.hashes.slice(0, 201),
        sealed_at: short(record.sealed_at),
        seal: short(record.seal)
      }, signal);
    } catch (error) {
      // No answer. Handled as unreachable below.
    }
    if (isStale()) return;

    const valid = answer && answer.status === 200 && answer.data ? answer.data.valid : undefined;
    const rejected = answer && (answer.status === 400 || answer.status === 413);
    if (typeof valid !== "boolean" && !rejected) {
      showStatus(checkStatus, "unreachable", "Could not reach the server", {
        text: "The check is not finished, so we cannot say if this record has changed. Check your connection, then try again."
      });
      checkRetry.hidden = false;
    } else if (valid !== true || result.fault) {
      showStatus(checkStatus, "altered", "This record was altered", {
        tape: "cut",
        word: "Seal broken",
        text: "The file does not match a seal from this site. Something in it was changed after sealing, or it was sealed somewhere else. Ask the person who sent it for the original file."
      });
    } else {
      showStatus(checkStatus, "intact", "Nothing has changed since it was sealed", {
        tape: "whole",
        word: "Unbroken",
        date: readableDate(record.sealed_at),
        text: "The place, rooms, notes and photos below are the same as when the record was sealed. The date does not show when the photos were taken."
      });
      drawCheckedRecord(record, result.rooms);
    }
    revealCheckStatus();
  }

  checkInput.addEventListener("change", () => {
    const file = checkInput.files[0];
    checkInput.value = "";
    if (file) runCheck(file);
  });

  checkRetry.addEventListener("click", () => {
    checkInput.focus({ preventScroll: true });
    if (lastCheckFile) runCheck(lastCheckFile);
  });

  /* ---------- Dropped files ---------- */

  const carriesFiles = (event) =>
    Boolean(event.dataTransfer) && Array.from(event.dataTransfer.types).includes("Files");

  dropArea.addEventListener("dragover", (event) => {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    dropArea.classList.add("dragging");
  });
  dropArea.addEventListener("dragleave", () => dropArea.classList.remove("dragging"));
  dropArea.addEventListener("drop", (event) => {
    dropArea.classList.remove("dragging");
    if (!carriesFiles(event)) return;
    event.preventDefault();
    const file = event.dataTransfer.files[0];
    if (file) runCheck(file);
  });

  // A file dropped beside a target would make the browser leave the page and
  // lose the draft. File inputs keep their own handling.
  const isFileInput = (node) => node instanceof HTMLInputElement && node.type === "file";
  for (const name of ["dragover", "drop"]) {
    window.addEventListener(name, (event) => {
      if (event.defaultPrevented || !carriesFiles(event) || isFileInput(event.target)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "none";
    });
  }

  /* ---------- Start ---------- */

  showStatus(checkStatus, "idle", "No file chosen yet", {
    text: "The result will appear here."
  });
  refresh();
})();
