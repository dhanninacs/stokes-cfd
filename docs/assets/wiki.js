// The wiki's search box: names first, then what they do. The list is made by docs/_wiki/make.py.
(function () {
  var form = document.querySelector("[data-seek]");
  if (!form || !window.fetch) return;
  var box = form.querySelector("input"), found = form.querySelector("[data-found]"), count = form.querySelector("[data-count]");
  var root = form.getAttribute("data-seek"), list = null, most = 12;
  form.hidden = false;
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var first = found.querySelector("a");
    if (first) first.click();
  });
  function load() {
    if (list) return Promise.resolve(list);
    return fetch(root + "find.json").then(function (r) { return r.json(); }).then(function (l) { return (list = l); });
  }
  function worth(item, words) {
    var name = item[0].toLowerCase(), says = item[1].toLowerCase(), sum = 0;
    for (var i = 0; i < words.length; i++) {
      var w = words[i], at = name.indexOf(w);
      if (name === w) sum += 12;
      else if (at === 0 || (at > 0 && /[\s-]/.test(name[at - 1]))) sum += 6;
      else if (at > 0) sum += 3;
      else if (says.indexOf(w) >= 0) sum += 1;
      else return 0;
    }
    return sum;
  }
  function show() {
    var words = box.value.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) { found.textContent = ""; count.textContent = ""; return; }
    load().then(function (l) {
      var hits = l.map(function (x, i) { return [worth(x, words), i, x]; }).filter(function (h) { return h[0]; });
      hits.sort(function (a, b) { return b[0] - a[0] || a[1] - b[1]; });
      found.textContent = "";
      hits.slice(0, most).forEach(function (h) {
        var li = document.createElement("li"), a = document.createElement("a"), b = document.createElement("b"), s = document.createElement("span");
        a.href = root + h[2][2]; b.textContent = h[2][0]; s.textContent = h[2][1];
        a.appendChild(b); a.appendChild(s); li.appendChild(a); found.appendChild(li);
      });
      count.textContent = !hits.length ? "Nothing by that name. Try a shorter word." : hits.length > most ? "The first " + most + " of " + hits.length : hits.length + (hits.length === 1 ? " match" : " matches");
    }).catch(function () { count.textContent = "The search list could not be loaded."; });
  }
  box.addEventListener("focus", load, { once: true });
  box.addEventListener("input", show);
})();
