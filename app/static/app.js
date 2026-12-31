(() => {
  let clientToastTimer;

  function showClientToast(message) {
    const toast = document.getElementById("client-toast");
    if (!toast) {
      return;
    }
    window.clearTimeout(clientToastTimer);
    const text = toast.querySelector("[data-client-toast-text]");
    if (text) {
      text.textContent = message;
    }
    toast.hidden = false;
    clientToastTimer = window.setTimeout(() => {
      toast.hidden = true;
    }, 4500);
  }

  function setupNavigation() {
    const toggle = document.getElementById("nav-toggle");
    const nav = document.getElementById("main-navigation");
    if (!toggle || !nav) {
      return;
    }
    const media = window.matchMedia("(max-width: 760px)");
    const setOpen = (open) => {
      const expanded = media.matches && open;
      nav.classList.toggle("is-collapsed", media.matches && !expanded);
      nav.classList.toggle("is-open", expanded);
      toggle.setAttribute("aria-expanded", String(expanded));
      toggle.setAttribute("aria-label", expanded ? toggle.dataset.labelClose : toggle.dataset.labelOpen);
    };
    const sync = () => {
      toggle.hidden = !media.matches;
      setOpen(false);
    };
    toggle.addEventListener("click", () => {
      setOpen(toggle.getAttribute("aria-expanded") !== "true");
    });
    if (media.addEventListener) {
      media.addEventListener("change", sync);
    } else {
      media.addListener(sync);
    }
    document.addEventListener("click", (event) => {
      document.querySelectorAll(".nav-more[open]").forEach((details) => {
        if (!details.contains(event.target)) {
          details.removeAttribute("open");
        }
      });
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        setOpen(false);
        document.querySelectorAll(".nav-more[open]").forEach((details) => details.removeAttribute("open"));
      }
    });
    sync();
  }

  function setupToasts() {
    document.querySelectorAll("[data-dismiss-toast]").forEach((button) => {
      button.hidden = false;
      button.addEventListener("click", () => {
        const toast = button.closest(".toast");
        if (toast) {
          toast.hidden = true;
        }
      });
    });
    document.querySelectorAll(".toast.success:not(#client-toast)").forEach((toast) => {
      const timer = window.setTimeout(() => {
        toast.hidden = true;
      }, 6000);
      toast.addEventListener("mouseenter", () => window.clearTimeout(timer), { once: true });
    });
    document.querySelectorAll("[data-toast-message]").forEach((element) => {
      element.addEventListener("click", () => showClientToast(element.dataset.toastMessage));
    });
  }

  function setupInstantSearch() {
    document.querySelectorAll("form[data-instant-search]").forEach((form) => {
      const input = form.querySelector("[data-search-input]");
      if (!input) {
        return;
      }
      const skeleton = form.parentElement.querySelector("[data-search-skeleton]");
      let timer;
      let lastValue = input.value;
      const submit = () => {
        window.clearTimeout(timer);
        form.setAttribute("aria-busy", "true");
        if (skeleton) {
          skeleton.hidden = false;
        }
        if (typeof form.requestSubmit === "function") {
          form.requestSubmit();
        } else {
          form.submit();
        }
      };
      const schedule = () => {
        window.clearTimeout(timer);
        if (input.value === lastValue) {
          return;
        }
        lastValue = input.value;
        form.setAttribute("aria-busy", "true");
        if (skeleton) {
          skeleton.hidden = false;
        }
        timer = window.setTimeout(submit, 450);
      };
      input.addEventListener("input", (event) => {
        if (!event.isComposing) {
          schedule();
        }
      });
      input.addEventListener("compositionend", schedule);
      form.querySelectorAll("select, input[type='checkbox']").forEach((input) => {
        input.addEventListener("change", submit);
      });
      form.addEventListener("submit", () => {
        window.clearTimeout(timer);
        form.setAttribute("aria-busy", "true");
      });
      window.addEventListener("pageshow", () => {
        window.clearTimeout(timer);
        lastValue = input.value;
        form.setAttribute("aria-busy", "false");
        form.classList.remove("is-searching");
        if (skeleton) {
          skeleton.hidden = true;
        }
      });
    });
  }

  function setupPagination() {
    document.querySelectorAll("[data-client-pagination]").forEach((container) => {
      const rows = Array.from(container.querySelectorAll(".result-row"));
      const nav = container.querySelector("[data-results-pagination]");
      if (!nav || rows.length === 0) {
        return;
      }
      const pageSize = Math.max(1, Number(container.dataset.pageSize) || 10);
      const pages = Math.ceil(rows.length / pageSize);
      if (pages <= 1) {
        return;
      }
      const previous = nav.querySelector("[data-page-prev]");
      const next = nav.querySelector("[data-page-next]");
      const status = nav.querySelector("[data-page-status]");
      let page = 1;
      const render = () => {
        rows.forEach((row, index) => {
          row.hidden = Math.floor(index / pageSize) !== page - 1;
        });
        nav.hidden = false;
        status.textContent = `Page ${page} / ${pages}`;
        previous.disabled = page === 1;
        next.disabled = page === pages;
      };
      previous.addEventListener("click", () => {
        page = Math.max(1, page - 1);
        render();
      });
      next.addEventListener("click", () => {
        page = Math.min(pages, page + 1);
        render();
      });
      render();
    });
  }

  function setupRelativeDates() {
    const locale = document.documentElement.lang === "en" ? "en" : "fr";
    const relative = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
    const day = 86400000;
    document.querySelectorAll("time[data-relative-date][datetime]").forEach((time) => {
      const date = new Date(time.getAttribute("datetime"));
      if (Number.isNaN(date.getTime())) {
        return;
      }
      const difference = date.getTime() - Date.now();
      const absolute = Math.abs(difference);
      let value;
      let unit;
      if (absolute < day) {
        const hours = Math.round(difference / 3600000);
        if (Math.abs(hours) < 1) {
          value = 0;
          unit = "day";
        } else {
          value = hours;
          unit = "hour";
        }
      } else {
        const days = Math.round(difference / day);
        if (Math.abs(days) < 7) {
          value = days;
          unit = "day";
        } else if (absolute < 30 * day) {
          value = Math.round(difference / (7 * day));
          unit = "week";
        } else {
          value = Math.round(difference / (30 * day));
          unit = "month";
        }
      }
      time.textContent = relative.format(value, unit);
    });
  }

  setupNavigation();
  setupToasts();
  setupInstantSearch();
  setupPagination();
  setupRelativeDates();
})();
