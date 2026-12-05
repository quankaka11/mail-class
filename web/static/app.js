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

  document.addEventListener("DOMContentLoaded", function () {
    setupRun();
    setupConfirm();
  });
})();
