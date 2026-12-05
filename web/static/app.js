// Bouton « Lancer le tri » : POST /api/run puis suivi de l'avancement.
(function () {
  "use strict";

  function fmt(template, params) {
    return template.replace(/\{(\w+)\}/g, function (_, k) { return params[k] != null ? params[k] : 0; });
  }

  function setupRun() {
    var btn = document.getElementById("run-btn");
    if (!btn) return;
    var status = document.getElementById("run-status");

    function poll(runId) {
      fetch("/api/runs/" + runId, { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (run) {
          var s = run.stats || {};
          var files = (s.OK || 0) + (s.MANUEL || 0) + (s.COMPTA || 0);
          status.textContent = fmt(btn.dataset.msgProgress, { messages: s.messages || 0, files: files });
          if (run.status === "running") {
            setTimeout(function () { poll(runId); }, 2000);
          } else {
            status.textContent = run.status === "error" ? btn.dataset.msgError : btn.dataset.msgDone;
            setTimeout(function () { window.location.reload(); }, 800);
          }
        })
        .catch(function () { setTimeout(function () { poll(runId); }, 4000); });
    }

    function busy() {
      btn.disabled = true;
      btn.textContent = btn.dataset.labelRunning;
    }

    btn.addEventListener("click", function () {
      busy();
      fetch("/api/run", { method: "POST", credentials: "same-origin" })
        .then(function (r) { return r.json().then(function (body) { return { code: r.status, body: body }; }); })
        .then(function (res) {
          if (res.code === 202) {
            poll(res.body.run_id);
          } else if (res.code === 409) {
            status.textContent = btn.dataset.msgConflict;
            if (res.body.run_id) poll(res.body.run_id);
          } else if (res.code === 401) {
            window.location.href = "/login";
          } else {
            throw new Error("HTTP " + res.code);
          }
        })
        .catch(function () {
          status.textContent = btn.dataset.msgError;
          btn.disabled = false;
          btn.textContent = btn.dataset.label;
        });
    });

    if (btn.dataset.running === "true" && btn.dataset.runId) poll(btn.dataset.runId);
  }

  function setupConfirm() {
    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
      form.addEventListener("submit", function (e) {
        if (!window.confirm(form.dataset.confirm)) e.preventDefault();
      });
    });
  }

  // Écran de validation : tout sélectionner, compteur, et cocher la ligne qu'on vient de corriger.
  function setupReview() {
    var form = document.getElementById("review-form");
    if (!form) return;
    var all = document.getElementById("sel-all");
    var counter = document.getElementById("sel-count");
    var boxes = Array.prototype.slice.call(form.querySelectorAll(".row-sel"));

    function refresh() {
      var n = boxes.filter(function (b) { return b.checked; }).length;
      if (counter) counter.textContent = counter.dataset.template.replace("{n}", n);
      if (all) {
        all.checked = n > 0 && n === boxes.length;
        all.indeterminate = n > 0 && n < boxes.length;
      }
    }
    if (all) all.addEventListener("change", function () {
      boxes.forEach(function (b) { b.checked = all.checked; });
      refresh();
    });
    boxes.forEach(function (b) { b.addEventListener("change", refresh); });
    form.querySelectorAll(".edit-chantier, .edit-doctype").forEach(function (el) {
      el.addEventListener("change", function () {
        var row = el.closest("tr");
        var box = row && row.querySelector(".row-sel");
        if (box) { box.checked = true; refresh(); }
      });
    });
    refresh();
  }

  document.addEventListener("DOMContentLoaded", function () {
    setupRun();
    setupConfirm();
    setupReview();
  });
})();
