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

  // The address is assembled only when someone asks for it, so it never sits in the page source.
  var parts = ["dhanninacs", "gmail.com"];
  var dialog = document.getElementById("contact");
  var mail = dialog && dialog.querySelector("[data-mail]");
  var copy = dialog && dialog.querySelector("[data-copy]");
  var copied = dialog && dialog.querySelector("[data-copied]");
  function address() { return parts[0] + "@" + parts[1]; }
  function reveal() {
    var a = address();
    mail.textContent = a;
    mail.href = "mailto:" + a + "?subject=" + encodeURIComponent("Stokes");
    mail.removeAttribute("data-mail");
    copy.hidden = false;
  }
  if (dialog) {
    document.querySelectorAll("[data-contact]").forEach(function (b) {
      b.addEventListener("click", function () {
        if (typeof dialog.showModal === "function") dialog.showModal();
        else dialog.setAttribute("open", "");
      });
    });
    mail.addEventListener("click", function (e) {
      if (mail.hasAttribute("data-mail")) { e.preventDefault(); reveal(); }
    });
    copy.addEventListener("click", function () {
      if (!navigator.clipboard) return;
      navigator.clipboard.writeText(address()).then(function () {
        copied.hidden = false;
        setTimeout(function () { copied.hidden = true; }, 1600);
      });
    });
    dialog.addEventListener("click", function (e) { if (e.target === dialog) dialog.close(); });
  }
})();
