/* MARANIA 360 — lightweight progressive enhancements (no dependencies). */
(function () {
  "use strict";

  function ready(fn) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", fn);
    } else {
      fn();
    }
  }

  ready(function () {
    initSidebar();
    initUserMenu();
    initAlerts();
    initAttendanceForm();
    initBobbinForm();
    initMendingForm();
    initFilterForms();
    initBulkSelection();
  });

  /* ------------------------------------------------------------------------
     Sidebar (mobile / tablet)
     ------------------------------------------------------------------------ */
  function initSidebar() {
    var toggle = document.getElementById("menuToggle");
    var backdrop = document.getElementById("sidebarBackdrop");
    var sidebar = document.getElementById("sidebar");
    if (!toggle || !sidebar) return;

    function setOpen(open) {
      document.body.classList.toggle("sidebar-open", open);
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    }

    toggle.addEventListener("click", function () {
      setOpen(!document.body.classList.contains("sidebar-open"));
    });

    if (backdrop) {
      backdrop.addEventListener("click", function () {
        setOpen(false);
      });
    }

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") setOpen(false);
    });

    sidebar.querySelectorAll("a").forEach(function (link) {
      link.addEventListener("click", function () {
        if (window.matchMedia("(max-width: 1080px)").matches) setOpen(false);
      });
    });
  }

  /* ------------------------------------------------------------------------
     Account dropdown
     ------------------------------------------------------------------------ */
  function initUserMenu() {
    var menus = document.querySelectorAll(".user-menu");
    if (!menus.length) return;

    menus.forEach(function (menu) {
      document.addEventListener("click", function (event) {
        if (menu.open && !menu.contains(event.target)) menu.open = false;
      });
      menu.addEventListener("keydown", function (event) {
        if (event.key === "Escape") menu.open = false;
      });
    });
  }

  /* ------------------------------------------------------------------------
     Auto-dismiss flash messages
     ------------------------------------------------------------------------ */
  function initAlerts() {
    document.querySelectorAll(".messages .alert").forEach(function (alert) {
      window.setTimeout(function () {
        alert.classList.add("alert-dismissing");
        window.setTimeout(function () {
          if (alert.parentElement) alert.remove();
        }, 280);
      }, 7000);
    });
  }

  /* ------------------------------------------------------------------------
     Attendance form: multiple check-in/check-out intervals
     ------------------------------------------------------------------------ */
  function initAttendanceForm() {
    var form = document.querySelector("[data-attendance-form]");
    if (!form) return;
    var status = form.querySelector("[data-attendance-status]");
    var section = form.querySelector("[data-punch-formset]");
    var nonWorking = ["ABSENT", "ON_LEAVE"];

    function syncStatus() {
      if (!status || !section) return;
      var isNonWorking = nonWorking.indexOf(status.value) !== -1;
      section.classList.toggle("hidden", isNonWorking);
    }

    if (status) {
      status.addEventListener("change", syncStatus);
      syncStatus();
    }
    initAttendanceLookup(form);
    initPunchFormset(form, section);
    initWorkingHours(form);
  }

  /* Live worked hours, overtime and per-interval hours (mirrors the server rules). */
  function initWorkingHours(form) {
    var summary = form.querySelector("[data-hours-summary]");
    if (!summary) return;
    var status = form.querySelector("[data-attendance-status]");
    var breakHours = parseFloat(summary.getAttribute("data-break-hours")) || 0;
    var threshold = parseFloat(summary.getAttribute("data-break-threshold")) || 0;
    var standard = parseFloat(summary.getAttribute("data-standard-hours")) || 0;
    var workedEl = summary.querySelector("[data-worked-total]");
    var overtimeEl = summary.querySelector("[data-overtime-total]");

    function round2(value) {
      return Math.round(value * 100) / 100;
    }

    function toMinutes(time) {
      return parseInt(time.slice(0, 2), 10) * 60 + parseInt(time.slice(3), 10);
    }

    function intervalHours(checkIn, checkOut) {
      var duration = (toMinutes(checkOut) - toMinutes(checkIn)) / 60;
      if (duration <= 0) return 0;
      if (duration > threshold) duration -= breakHours;
      return Math.max(0, round2(duration));
    }

    function recalc() {
      var total = 0;
      form.querySelectorAll("[data-punch-row]").forEach(function (row) {
        if (row.classList.contains("punch-row-removed")) return;
        var inInput = row.querySelector("input[name$='-check_in']");
        var outInput = row.querySelector("input[name$='-check_out']");
        var hoursEl = row.querySelector("[data-interval-hours]");
        var checkIn = parseTimeValue(inInput ? inInput.value : "");
        var checkOut = parseTimeValue(outInput ? outInput.value : "");
        var hours = 0;
        var label = "—";
        if (checkIn && checkOut) {
          hours = intervalHours(checkIn, checkOut);
          label = hours.toFixed(2) + " h";
        } else if (checkIn) {
          label = "open";
        }
        if (hoursEl) hoursEl.textContent = label;
        total += hours;
      });

      var current = status ? status.value : "";
      var working = current === "PRESENT" || current === "LATE" || current === "HALF_DAY";
      var worked = working ? round2(total) : 0;
      var overtime = (current === "PRESENT" || current === "LATE")
        ? round2(Math.max(0, worked - standard))
        : 0;
      if (workedEl) workedEl.textContent = worked.toFixed(2);
      if (overtimeEl) overtimeEl.textContent = overtime.toFixed(2);
    }

    form.addEventListener("input", recalc);
    form.addEventListener("change", recalc);
    form.addEventListener("focusout", recalc);
    recalc();
  }

  function notifyChange(element) {
    element.dispatchEvent(new Event("input", { bubbles: true }));
  }

  /* When an employee and date are chosen and a record already exists, open it. */
  function initAttendanceLookup(form) {
    var lookupUrl = form.getAttribute("data-lookup-url");
    var employee = form.querySelector("#id_employee");
    var day = form.querySelector("#id_date");
    if (!lookupUrl || !employee || !day) return;

    var lastKey = "";
    function check() {
      if (!employee.value || !day.value) return;
      var key = employee.value + "|" + day.value;
      if (key === lastKey) return;
      lastKey = key;
      var url = lookupUrl + "?employee=" + encodeURIComponent(employee.value) +
        "&date=" + encodeURIComponent(day.value);
      fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (response) { return response.ok ? response.json() : null; })
        .then(function (data) {
          if (data && data.exists) window.location.href = data.url;
        })
        .catch(function () {});
    }
    employee.addEventListener("change", check);
    day.addEventListener("change", check);
  }

  /* ------------------------------------------------------------------------
     Time entry helpers: typed shortcuts (9, 930, 2pm), arrow keys, ±15 min
     ------------------------------------------------------------------------ */
  function pad2(number) {
    return (number < 10 ? "0" : "") + number;
  }

  function parseTimeValue(raw) {
    var text = String(raw || "").replace(/\s+/g, "").toLowerCase();
    if (!text) return "";
    var match = text.match(/^(\d{1,2})(?:[:.h]?(\d{2}))?(?:([ap])\.?m?\.?)?$/);
    if (!match) return null;
    var hour = parseInt(match[1], 10);
    var minute = match[2] ? parseInt(match[2], 10) : 0;
    var meridiem = match[3];
    if (meridiem) {
      if (hour < 1 || hour > 12) return null;
      if (meridiem === "p" && hour < 12) hour += 12;
      if (meridiem === "a" && hour === 12) hour = 0;
    }
    if (hour > 23 || minute > 59) return null;
    return pad2(hour) + ":" + pad2(minute);
  }

  function normalizeTimeInput(input) {
    var value = parseTimeValue(input.value);
    if (value === null) {
      input.classList.add("is-invalid");
      return;
    }
    input.classList.remove("is-invalid");
    input.value = value;
  }

  function stepTime(input, minutes) {
    var current = parseTimeValue(input.value);
    var base;
    if (current) {
      base = parseInt(current.slice(0, 2), 10) * 60 + parseInt(current.slice(3), 10);
    } else {
      var now = new Date();
      base = now.getHours() * 60 + now.getMinutes();
    }
    var next = Math.min(1439, Math.max(0, base + minutes));
    input.value = pad2(Math.floor(next / 60)) + ":" + pad2(next % 60);
    input.classList.remove("is-invalid");
    notifyChange(input);
  }

  function enhanceTimeInputs(root) {
    root.querySelectorAll("input[data-time-input]").forEach(function (input) {
      if (input.getAttribute("data-enhanced")) return;
      input.setAttribute("data-enhanced", "1");

      input.addEventListener("blur", function () { normalizeTimeInput(input); });
      input.addEventListener("input", function () { input.classList.remove("is-invalid"); });
      input.addEventListener("keydown", function (event) {
        if (event.key === "ArrowUp" || event.key === "ArrowDown") {
          event.preventDefault();
          stepTime(input, event.key === "ArrowUp" ? 15 : -15);
        }
      });

      var tools = document.createElement("div");
      tools.className = "time-tools";
      [["−15", -15], ["+15", 15]].forEach(function (item) {
        var button = document.createElement("button");
        button.type = "button";
        button.textContent = item[0];
        button.title = "Move the time by " + item[0] + " minutes";
        button.addEventListener("click", function () {
          stepTime(input, item[1]);
          input.focus();
        });
        tools.appendChild(button);
      });
      var nowButton = document.createElement("button");
      nowButton.type = "button";
      nowButton.textContent = "Now";
      nowButton.title = "Use the current time";
      nowButton.addEventListener("click", function () {
        var now = new Date();
        input.value = pad2(now.getHours()) + ":" + pad2(now.getMinutes());
        input.classList.remove("is-invalid");
        notifyChange(input);
      });
      tools.appendChild(nowButton);
      input.insertAdjacentElement("afterend", tools);
    });
  }

  function initPunchFormset(form, section) {
    if (!section) return;
    var rowsContainer = section.querySelector("[data-punch-rows]");
    var template = form.querySelector("#punchEmptyTemplate");
    var addButton = section.querySelector("[data-add-punch]");
    var totalForms = form.querySelector("input[name='punches-TOTAL_FORMS']");
    if (!rowsContainer || !template || !totalForms) return;

    section.classList.add("js-punch");

    function updateNumbers() {
      var visibleIndex = 0;
      rowsContainer.querySelectorAll("[data-punch-row]").forEach(function (row) {
        if (row.classList.contains("punch-row-removed")) return;
        visibleIndex += 1;
        var badge = row.querySelector("[data-punch-index]");
        if (badge) badge.textContent = String(visibleIndex);
      });
    }

    function bindRemove(row) {
      var button = row.querySelector("[data-remove-punch]");
      if (!button) return;
      button.addEventListener("click", function () {
        var deleteInput = row.querySelector("input[name$='-DELETE']");
        if (deleteInput) deleteInput.checked = true;
        row.classList.add("punch-row-removed");
        updateNumbers();
        notifyChange(rowsContainer);
      });
    }

    rowsContainer.querySelectorAll("[data-punch-row]").forEach(bindRemove);
    enhanceTimeInputs(section);

    if (addButton) {
      addButton.addEventListener("click", function () {
        var index = parseInt(totalForms.value, 10) || 0;
        var wrapper = document.createElement("div");
        wrapper.innerHTML = template.innerHTML.replace(/__prefix__/g, String(index)).trim();
        var row = wrapper.firstElementChild;
        if (!row) return;
        rowsContainer.appendChild(row);
        totalForms.value = String(index + 1);
        bindRemove(row);
        enhanceTimeInputs(row);
        updateNumbers();
        notifyChange(rowsContainer);
        var firstInput = row.querySelector("input[type='time']");
        if (firstInput) firstInput.focus();
      });
    }

    updateNumbers();
  }

  /* ------------------------------------------------------------------------
     Bobbin form: toggle return breakdown and validate totals live
     ------------------------------------------------------------------------ */
  function initBobbinForm() {
    var typeSelect = document.querySelector("[data-bobbin-type]");
    if (!typeSelect) return;
    var form = typeSelect.closest("form");
    var quantity = form.querySelector("[data-bobbin-quantity]");
    var fields = Array.prototype.slice.call(form.querySelectorAll("[data-bobbin-breakdown]"));
    var note = form.querySelector("[data-bobbin-note]");
    var totalEl = form.querySelector("[data-bobbin-total]");

    function breakdownTotal() {
      return fields.reduce(function (sum, input) {
        var value = parseInt(input.value || "0", 10);
        return sum + (isNaN(value) ? 0 : value);
      }, 0);
    }

    function updateTotal() {
      if (!totalEl) return;
      var qty = parseInt(quantity && quantity.value ? quantity.value : "0", 10) || 0;
      var total = breakdownTotal();
      totalEl.textContent = total + " / " + qty + " accounted";
      totalEl.classList.toggle("text-danger", total !== qty);
      totalEl.classList.toggle("text-success", total === qty && qty > 0);
    }

    function sync() {
      var isReturn = typeSelect.value === "RETURN";
      fields.forEach(function (input) {
        var group = input.closest(".form-group");
        if (group) group.classList.toggle("hidden", !isReturn);
        if (!isReturn) input.value = "0";
      });
      if (note) note.classList.toggle("hidden", isReturn);
      if (totalEl) totalEl.closest(".form-group").classList.toggle("hidden", !isReturn);
      // Update quantity help text label to match the selected transaction type.
      if (quantity) {
        quantity.setAttribute(
          "placeholder",
          isReturn ? "Total returned / accounted" : "Number of bobbins issued"
        );
      }
      updateTotal();
    }

    typeSelect.addEventListener("change", sync);
    fields.forEach(function (input) {
      input.addEventListener("input", updateTotal);
    });
    if (quantity) quantity.addEventListener("input", updateTotal);
    sync();
  }

  /* ------------------------------------------------------------------------
     Mending form: reasonable defaults when status changes
     ------------------------------------------------------------------------ */
  function initMendingForm() {
    var status = document.querySelector("[data-mending-status]");
    if (!status) return;
    var form = status.closest("form");
    var started = form.querySelector("[data-mending-start]");
    var completed = form.querySelector("[data-mending-complete]");
    var qtyAssigned = form.querySelector("[data-mending-qty-assigned]");
    var qtyDone = form.querySelector("[data-mending-qty-done]");
    if (!started || !completed || !qtyAssigned || !qtyDone) return;

    function sync() {
      var value = status.value;
      if (value === "PENDING") {
        started.value = "";
        completed.value = "";
        qtyDone.value = "0";
      } else if (value === "IN_PROGRESS") {
        completed.value = "";
      } else if (value === "COMPLETED") {
        var assigned = parseInt(qtyAssigned.value || "0", 10) || 0;
        var done = parseInt(qtyDone.value || "0", 10) || 0;
        if (done === 0 && assigned > 0) qtyDone.value = String(assigned);
      } else if (value === "CANCELLED") {
        completed.value = "";
      }
    }

    var previous = status.value;
    status.addEventListener("change", function () {
      if (status.value !== previous) {
        sync();
        previous = status.value;
      }
    });
    qtyAssigned.addEventListener("input", function () {
      if (status.value === "COMPLETED") {
        var done = parseInt(qtyDone.value || "0", 10) || 0;
        if (done === 0) qtyDone.value = qtyAssigned.value;
      }
    });
  }

  /* ------------------------------------------------------------------------
     Filter forms: submit when a select changes (except date/text fields)
     ------------------------------------------------------------------------ */
  /* Bulk attendance: "select all" ticks every visible record. */
  function initBulkSelection() {
    var selectAll = document.querySelector("[data-select-all]");
    if (!selectAll) return;
    selectAll.addEventListener("change", function () {
      document.querySelectorAll("input[data-bulk-id]").forEach(function (box) {
        box.checked = selectAll.checked;
      });
    });
  }

  function initFilterForms() {
    document.querySelectorAll("[data-autosubmit] select").forEach(function (select) {
      select.addEventListener("change", function () {
        var form = select.closest("form");
        if (form) {
          var filtered = form.querySelector("input[name='filtered']");
          if (filtered) filtered.value = "1";
          form.submit();
        }
      });
    });
  }
})();
