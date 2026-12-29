(() => {
  const state = { locale: "fr", filter: "all", query: "", page: 1, pageSize: 4 };
  const rows = Array.from(document.querySelectorAll(".result-row"));
  const beforeView = document.getElementById("before-view");
  const afterView = document.getElementById("after-view");
  const searchInput = document.getElementById("demo-q");
  const searchForm = document.getElementById("demo-search");
  const skeleton = document.getElementById("search-skeleton");
  const resultCount = document.getElementById("result-count");
  const emptyState = document.getElementById("empty-state");
  const pagination = document.getElementById("demo-pagination");
  const pageStatus = document.getElementById("page-status");
  const pagePrev = document.getElementById("page-prev");
  const pageNext = document.getElementById("page-next");
  const navToggle = document.getElementById("nav-toggle");
  const nav = document.getElementById("demo-nav");
  const toast = document.getElementById("demo-toast");
  let searchTimer;
  let toastTimer;

  const messages = {
    fr: {
      results: (count) => `${count} résultat${count > 1 ? "s" : ""}`,
      page: (page, pages) => `Page ${page} / ${pages}`,
      demo: "Démonstration statique : aucune action réelle.",
      create: "Démonstration : aucune fiche ne sera créée.",
      export: "Démonstration : aucun export CSV n’a été effectué.",
      navigation: "Démonstration : la navigation réelle n’est pas modifiée.",
      location: "Dans l’application réelle, ce lien exigera une localisation structurée.",
      units: "Démonstration : aucune unité n’est modifiée.",
      imports: "Démonstration : aucun import n’est modifié.",
      entry: "Démonstration : aucune fiche réelle n’est ouverte."
    },
    en: {
      results: (count) => `${count} result${count === 1 ? "" : "s"}`,
      page: (page, pages) => `Page ${page} / ${pages}`,
      demo: "Static demo: no real action.",
      create: "Demo: no entry will be created.",
      export: "Demo: no CSV export was performed.",
      navigation: "Demo: real navigation is unchanged.",
      location: "In the real app, this link will require a structured location.",
      units: "Demo: no unit is changed.",
      imports: "Demo: no import is changed.",
      entry: "Demo: no real entry is opened."
    }
  };

  function normalize(value) {
    return value
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .trim();
  }

  function showToast(message) {
    window.clearTimeout(toastTimer);
    toast.textContent = message;
    toast.hidden = false;
    toastTimer = window.setTimeout(() => {
      toast.hidden = true;
    }, 3600);
  }

  function updateDates() {
    const locale = state.locale === "fr" ? "fr-FR" : "en-GB";
    const relative = new Intl.RelativeTimeFormat(state.locale, { numeric: "auto" });
    const exact = new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" });
    document.querySelectorAll("[data-relative-date]").forEach((time) => {
      const days = Number(time.closest("tr").dataset.daysAgo);
      const date = new Date();
      date.setDate(date.getDate() - days);
      time.dateTime = date.toISOString();
      time.title = exact.format(date);
      if (days < 7) {
        time.textContent = relative.format(-days, "day");
      } else if (days < 30) {
        time.textContent = relative.format(-Math.floor(days / 7), "week");
      } else {
        time.textContent = relative.format(-Math.floor(days / 30), "month");
      }
    });
  }

  function updateFilterButtons() {
    document.querySelectorAll("[data-filter]").forEach((button) => {
      const active = button.dataset.filter === state.filter;
      button.setAttribute("aria-pressed", String(active));
      button.classList.toggle("active", active);
    });
  }

  function render() {
    const query = normalize(state.query);
    const filtered = rows.filter((row) => {
      const typeMatches = state.filter === "all" || row.dataset.type === state.filter;
      return typeMatches && (!query || normalize(row.textContent).includes(query));
    });
    const pages = Math.max(1, Math.ceil(filtered.length / state.pageSize));
    state.page = Math.min(state.page, pages);
    const start = (state.page - 1) * state.pageSize;
    const visible = filtered.slice(start, start + state.pageSize);
    rows.forEach((row) => {
      row.hidden = true;
    });
    visible.forEach((row) => {
      row.hidden = false;
    });
    emptyState.hidden = filtered.length !== 0;
    resultCount.textContent = messages[state.locale].results(filtered.length);
    pagination.hidden = filtered.length <= state.pageSize;
    pageStatus.textContent = messages[state.locale].page(state.page, pages);
    pagePrev.disabled = state.page === 1;
    pageNext.disabled = state.page === pages;
    updateFilterButtons();
  }

  function translate() {
    document.documentElement.lang = state.locale;
    document.title = state.locale === "fr" ? "Lab — Maquette Recherche" : "Lab — Search design preview";
    document.querySelectorAll("[data-fr][data-en]").forEach((element) => {
      element.textContent = element.dataset[state.locale];
    });
    document.querySelectorAll("[data-fr-placeholder][data-en-placeholder]").forEach((element) => {
      element.placeholder = element.dataset[`${state.locale}Placeholder`];
    });
    document.querySelectorAll("[data-fr-aria-label][data-en-aria-label]").forEach((element) => {
      element.setAttribute("aria-label", element.dataset[`${state.locale}AriaLabel`]);
    });
    document.querySelectorAll("[data-set-locale]").forEach((button) => {
      if (button.id === "language-toggle") {
        const next = state.locale === "fr" ? "en" : "fr";
        button.dataset.setLocale = next;
        button.textContent = next.toUpperCase();
      } else {
        button.setAttribute("aria-pressed", String(button.dataset.setLocale === state.locale));
      }
    });
    updateDates();
    render();
  }

  function setLocale(locale) {
    if (!["fr", "en"].includes(locale)) {
      return;
    }
    state.locale = locale;
    translate();
  }

  function setFilter(filter) {
    window.clearTimeout(searchTimer);
    skeleton.hidden = true;
    state.filter = filter;
    state.page = 1;
    render();
  }

  function scheduleSearch() {
    window.clearTimeout(searchTimer);
    state.query = searchInput.value;
    state.page = 1;
    skeleton.hidden = false;
    document.querySelector(".results-card").setAttribute("aria-busy", "true");
    searchTimer = window.setTimeout(() => {
      render();
      skeleton.hidden = true;
      document.querySelector(".results-card").setAttribute("aria-busy", "false");
    }, 180);
  }

  document.querySelectorAll("[data-set-locale]").forEach((button) => {
    button.addEventListener("click", () => setLocale(button.dataset.setLocale));
  });

  document.querySelectorAll("[data-view]").forEach((button) => {
    button.addEventListener("click", () => {
      const view = button.dataset.view;
      beforeView.hidden = view !== "before";
      afterView.hidden = view !== "after";
      document.querySelectorAll("[data-view]").forEach((viewButton) => {
        viewButton.setAttribute("aria-pressed", String(viewButton === button));
      });
    });
  });

  document.querySelectorAll("[data-filter]").forEach((button) => {
    button.addEventListener("click", () => setFilter(button.dataset.filter));
  });

  searchInput.addEventListener("input", (event) => {
    if (!event.isComposing) {
      scheduleSearch();
    }
  });
  searchInput.addEventListener("compositionend", scheduleSearch);
  searchForm.addEventListener("submit", (event) => {
    event.preventDefault();
    window.clearTimeout(searchTimer);
    state.query = searchInput.value;
    state.page = 1;
    skeleton.hidden = true;
    render();
  });

  pagePrev.addEventListener("click", () => {
    state.page = Math.max(1, state.page - 1);
    render();
  });
  pageNext.addEventListener("click", () => {
    state.page += 1;
    render();
  });

  document.getElementById("export-demo").addEventListener("click", () => {
    showToast(messages[state.locale].export);
  });

  document.querySelectorAll("[data-demo-action]").forEach((element) => {
    element.addEventListener("click", (event) => {
      event.preventDefault();
      const action = element.dataset.demoAction;
      showToast(messages[state.locale][action] || messages[state.locale].demo);
    });
  });

  navToggle.addEventListener("click", () => {
    const open = nav.classList.toggle("is-open");
    navToggle.setAttribute("aria-expanded", String(open));
  });

  document.addEventListener("click", (event) => {
    document.querySelectorAll(".nav-more[open]").forEach((details) => {
      if (!details.contains(event.target)) {
        details.removeAttribute("open");
      }
    });
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      nav.classList.remove("is-open");
      navToggle.setAttribute("aria-expanded", "false");
      document.querySelectorAll(".nav-more[open]").forEach((details) => details.removeAttribute("open"));
      toast.hidden = true;
    }
  });

  translate();
})();
