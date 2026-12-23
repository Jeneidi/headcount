// Headcount: replays the real event log of one build. Nothing here is scripted by hand.
(async () => {
  const $ = (s, el = document) => el.querySelector(s);
  const ROLE = { pm: "Product manager", architect: "Software architect", backend: "Backend developer", frontend: "Frontend agent", qa: "QA tester", reviewer: "Code reviewer" };
  const STAGE = ["design", "building", "testing", "review", "done"];

  // Phone tab bar: mark the section on screen.
  const tabs = [...document.querySelectorAll(".tabbar a")];
  const spy = () => {
    let cur = null;
    for (const a of tabs) if ($(a.hash).getBoundingClientRect().top < innerHeight * 0.45) cur = a;
    if (innerHeight + scrollY >= document.documentElement.scrollHeight - 2) cur = tabs.at(-1);
    tabs.forEach((a) => a.setAttribute("aria-current", String(a === cur)));
  };
  addEventListener("scroll", spy, { passive: true });
  spy();

  const box = $(".replay");
  if (!box) return;
  const events = await (await fetch("run.json")).json();
  const feed = $(".feed"), range = $(".bar input"), play = $(".bar .btn"), out = $(".bar output"), dialog = $("dialog");
  const desks = Object.fromEntries([...document.querySelectorAll(".desks .mate")].map((d) => [d.dataset.role, d]));
  const total = events.at(-1).t;
  range.max = events.length;
  let at = 0, timer = null;

  const message = (e) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `msg ${e.tone || ""}`;
    const who = document.createElement("b"), p = document.createElement("p");
    who.textContent = e.head;
    p.textContent = e.text;
    b.append(who, p);
    b.setAttribute("aria-label", `${e.head}: ${e.text}. Open the full text`);
    b.onclick = () => {
      $("header span", dialog).textContent = e.head;
      $("pre", dialog).textContent = e.full || e.text;
      dialog.showModal();
      dialog.scrollTop = 0;
    };
    return b;
  };

  const draw = () => {
    const past = events.slice(0, at), last = past.at(-1);
    feed.replaceChildren(...past.slice(-6).map(message));
    if (feed.lastChild) for (const m of [...feed.children].slice(0, -1)) m.style.animation = "none";
    const stage = last?.stage ?? "design";
    const reached = STAGE.indexOf(stage === "fixing" ? "building" : stage);
    document.querySelectorAll(".stages li").forEach((li, i) => li.classList.toggle("on", i === reached));
    for (const [role, el] of Object.entries(desks)) {
      const busy = at < events.length && (last?.busy ?? ["pm"]).includes(role);
      el.classList.toggle("busy", busy);
      el.classList.toggle("said", last?.who === role);
      $("small", el).textContent = busy ? "working" : "";
    }
    range.value = at;
    const s = last?.t ?? 0;
    out.textContent = `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")} of ${Math.floor(total / 60)}:${String(Math.round(total % 60)).padStart(2, "0")}, $${(last?.cost ?? 0).toFixed(2)} spent`;
    play.textContent = timer ? "Pause" : at >= events.length ? "Replay" : "Play";
  };
  const stop = () => { clearTimeout(timer); timer = null; draw(); };
  const step = () => {
    at++;
    if (at >= events.length) return stop();
    timer = setTimeout(step, 1500);
    draw();
  };
  play.onclick = () => {
    if (timer) return stop();
    if (at >= events.length) at = 0;
    step();
  };
  range.oninput = () => { at = +range.value; stop(); };
  $("header .btn", dialog).onclick = () => dialog.close();
  dialog.onclick = (e) => { if (e.target === dialog) dialog.close(); };

  if (matchMedia("(prefers-reduced-motion: reduce)").matches) { at = events.length; draw(); }
  else {
    draw();
    new IntersectionObserver(([e], io) => { if (e.isIntersecting && !timer && at === 0) { io.disconnect(); step(); } }, { threshold: 0.35 }).observe(box);
  }
})();
