// The results picker, the install tabs, visit counting and the contact dialog.
(function () {
  // Results: one flow, three fields. The pictures share a frame, so only the colours change.
  document.querySelectorAll("[data-fields]").forEach(function (box) {
    var buttons = box.querySelectorAll("[data-field]");
    buttons.forEach(function (b) {
      b.addEventListener("click", function () {
        buttons.forEach(function (x) { x.setAttribute("aria-pressed", String(x === b)); });
        box.querySelectorAll("[data-shot]").forEach(function (i) {
          i.hidden = i.getAttribute("data-shot") !== b.getAttribute("data-field");
        });
      });
    });
  });

  // Install: a segmented control picks the platform. Without script both snippets show.
  var seg = document.querySelector("[data-seg]");
  if (seg) {
    var tabs = Array.prototype.slice.call(seg.querySelectorAll('[role="tab"]'));
    var select = function (tab, focus) {
      tabs.forEach(function (t) {
        var on = t === tab;
        t.setAttribute("aria-selected", String(on));
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      if (focus) tab.focus();
    };
    tabs.forEach(function (t, i) {
      t.addEventListener("click", function () { select(t, false); });
      t.addEventListener("keydown", function (e) {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        e.preventDefault();
        select(tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length], true);
      });
    });
    // Open on the visitor's own platform when it is obvious.
    var linux = /Linux|X11/.test(navigator.userAgent) && !/Android/.test(navigator.userAgent);
    seg.hidden = false;
    select(tabs[linux ? 1 : 0], false);
  }

  // Guides: a list of the page's own headings, with the one being read marked, and a copy button on
  // each block of code. Without script the page reads the same.
  var toc = document.querySelector("[data-toc]");
  var heads = Array.prototype.slice.call(document.querySelectorAll(".prose h2[id]"));
  if (toc && heads.length > 2 && "IntersectionObserver" in window) {
    var links = heads.map(function (h) {
      var li = document.createElement("li"), a = document.createElement("a");
      a.href = "#" + h.id; a.textContent = h.textContent;
      li.appendChild(a); toc.querySelector("ol").appendChild(li);
      return a;
    });
    toc.hidden = false;
    var mark = function () {
      var at = 0;
      heads.forEach(function (h, i) { if (h.getBoundingClientRect().top < 140) at = i; });
      links.forEach(function (a, i) { if (i === at) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current"); });
    };
    var due = false;
    window.addEventListener("scroll", function () {
      if (due) return;
      due = true; requestAnimationFrame(function () { due = false; mark(); });
    }, { passive: true });
    mark();
  }
  if (navigator.clipboard) document.querySelectorAll("main pre").forEach(function (pre) {
    var holder = document.createElement("div"), b = document.createElement("button");
    holder.className = "code"; b.type = "button"; b.className = "copy"; b.textContent = "Copy";
    b.setAttribute("aria-label", "Copy this code");
    pre.parentNode.insertBefore(holder, pre); holder.appendChild(pre); holder.appendChild(b);
    b.addEventListener("click", function () {
      navigator.clipboard.writeText(pre.textContent.replace(/\n$/, "")).then(function () {
        b.textContent = "Copied"; setTimeout(function () { b.textContent = "Copy"; }, 1600);
      });
    });
  });
  // A guide's screenshots open at full size.
  document.querySelectorAll(".prose p > img").forEach(function (img) {
    var a = document.createElement("a");
    a.href = img.src; a.className = "shot"; a.setAttribute("aria-label", "Open full size: " + img.alt);
    img.parentNode.insertBefore(a, img); a.appendChild(img);
  });

  // The Reynolds number calculator.
  var calc = document.querySelector("[data-calc]");
  if (calc) {
    var work = function () {
      var e = calc.elements, v = +e.speed.value, d = +e.size.value / 1000, says = calc.querySelector("[data-calc-says]"), at = calc.querySelector("[data-calc-re]");
      var re = v * d / +e.fluid.value;
      if (!(re > 0) || !isFinite(re)) { at.textContent = "Re"; says.textContent = "Enter a speed and a diameter above zero."; return; }
      at.textContent = "Re " + (re < 100 ? +re.toPrecision(2) : +re.toPrecision(3)).toLocaleString("en-AU");
      says.textContent = e.shape.value === "pipe"
        ? re < 2300 ? "Laminar. In Stokes, set Flow to Laminar."
          : re < 4000 ? "In between: it can be laminar, turbulent or switch. Treat any single model with care."
            : "Turbulent, in most pipes. In Stokes, set Flow to Turbulent k-ω SST or k-ε."
        : re < 47 ? "A steady wake. A steady, laminar run suits it."
          : re < 190 ? "Regular shedding. Run it laminar and transient."
            : "Shedding, with a wake that is three-dimensional. Run it transient and in 3D, or accept an average from a turbulence model.";
    };
    calc.addEventListener("input", work);
    calc.addEventListener("submit", function (e) { e.preventDefault(); });
    work();
  }

  // Analytics: GoatCounter, which counts visits without cookies, so there is no consent banner. The
  // site code comes from a meta tag the layout writes when one is configured; with none, no request
  // leaves the page. count.js sends the page view itself; named clicks and the demo video are events
  // queued here until it arrives, so a click before load is not lost.
  var gcMeta = document.querySelector('meta[name="stokes-goatcounter"]');
  var gcSite = gcMeta && gcMeta.content;
  var gcQueue = [];
  function track(name, label) {
    var event = { path: name, title: label || name, event: true };
    if (window.goatcounter && typeof window.goatcounter.count === "function") window.goatcounter.count(event);
    else gcQueue.push(event);
  }
  if (gcSite) {
    var gcScript = document.createElement("script");
    gcScript.async = true;
    gcScript.setAttribute("data-goatcounter", "https://" + gcSite + ".goatcounter.com/count");
    gcScript.src = "https://gc.zgo.at/count.js";
    gcScript.addEventListener("load", function () {
      if (!window.goatcounter || typeof window.goatcounter.count !== "function") return;
      gcQueue.splice(0).forEach(function (event) { window.goatcounter.count(event); });
    });
    document.head.appendChild(gcScript);
    // Named clicks: any element with data-track sends an event of that name.
    document.addEventListener("click", function (e) {
      var el = e.target.closest && e.target.closest("[data-track]");
      if (el) track(el.getAttribute("data-track"), el.getAttribute("data-track-label") || el.textContent.trim().slice(0, 100));
    });
    // Films: a play and a finish, once per page view. The home page's keeps its first event names;
    // the others carry the film's name (data-film), so each case run is counted on its own.
    document.querySelectorAll(".film video").forEach(function (film) {
      var name = film.getAttribute("data-film") || "agent";
      var tail = name === "agent" ? "" : "_" + name;
      var label = name === "agent" ? "Demo video" : "Video " + name;
      var played = false, ended = false;
      film.addEventListener("play", function () { if (!played) { played = true; track("video_play" + tail, label + ": play"); } });
      film.addEventListener("ended", function () { if (!ended) { ended = true; track("video_complete" + tail, label + ": watched to the end"); } });
    });
  }

  // The message box. Every "contact" button opens it, with its subject already chosen (data-contact).
  // The message goes to the form service, which emails it on: no address is on the page or in here.
  var dialog = document.getElementById("contact");
  var form = dialog && dialog.querySelector("[data-message]");
  if (dialog) {
    document.querySelectorAll("[data-contact]").forEach(function (b) {
      b.addEventListener("click", function () {
        var topic = b.getAttribute("data-contact");
        if (form) { again(); if (topic) form.elements.topic.value = topic; about(); }
        if (typeof dialog.showModal === "function") dialog.showModal();
        else dialog.setAttribute("open", "");
      });
    });
    dialog.addEventListener("click", function (e) { if (e.target === dialog) dialog.close(); });
  }
  // The side of the box says what is useful to know for the subject chosen.
  var LEADS = {
    question: ["What are you working on?", "Ask anything about Stokes, OpenFOAM or a case of your own. A person answers."],
    cloud: ["Tell us about your runs.", "What flows, and round what? Roughly how many cells, how often, and is it for work? Please leave out anything confidential."],
    licence: ["Using Stokes at work?", "Say who would use it, how many of you there are, and for what kind of work."],
    consulting: ["Got a flow problem?", "Describe the part, the fluid and the question you need answered. Please leave out anything confidential."]
  };
  function about() {
    var lead = LEADS[form.elements.topic.value];
    form.querySelector("[data-title]").textContent = lead[0];
    form.querySelector("[data-lead]").textContent = lead[1];
  }
  function again() { form.querySelector("[data-done]").hidden = true; form.querySelector("[data-write]").hidden = false; }
  if (form) {
    var said = form.querySelector("[data-said]"), send = form.querySelector("[data-send]");
    form.addEventListener("change", function (e) { if (e.target.name === "topic") about(); });
    form.querySelector("[data-again]").addEventListener("click", function () { again(); form.elements.message.focus(); });
    form.querySelector("[data-shut]").addEventListener("click", function () { dialog.close(); });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var data = {};
      new FormData(form).forEach(function (v, k) { data[k] = v; });
      var topic = form.elements.topic.value;
      data.topic = form.querySelector("[name=topic]:checked").parentNode.textContent.trim();
      data.subject = "Stokes: " + data.topic;
      data.page = location.pathname;
      send.disabled = true; send.textContent = "Sending…"; said.textContent = "";
      var stop = new AbortController(), timer = setTimeout(function () { stop.abort(); }, 20000);
      fetch(form.action, { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(data), signal: stop.signal })
        .then(function (r) { return r.json().then(function (j) { if (!r.ok || !j.success) throw new Error("refused"); }); })
        .then(function () {
          form.elements.message.value = "";
          form.querySelector("[data-to]").textContent = data.email;
          form.querySelector("[data-write]").hidden = true;
          var done = form.querySelector("[data-done]");
          done.hidden = false; done.focus();
          track("contact_sent_" + topic, "Message sent: " + data.topic);
        })
        .catch(function () { // the message stays in the box, so nothing typed is lost
          said.textContent = "That did not send. Your message is still here: please try again in a minute.";
        })
        .then(function () { clearTimeout(timer); send.disabled = false; send.textContent = "Send"; });
    });
  }
})();
