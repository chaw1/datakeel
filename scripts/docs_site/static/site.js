/* Copyright 2026 Datakeel contributors — SPDX-License-Identifier: Apache-2.0 */
(function () {
  var storageKey = "datakeel.site.theme";
  var root = document.documentElement;
  var saved = null;
  try {
    saved = localStorage.getItem(storageKey);
  } catch (err) {
    saved = null;
  }
  if (saved === "dark" || saved === "light") {
    root.setAttribute("data-theme", saved);
  }

  function currentTheme() {
    var explicit = root.getAttribute("data-theme");
    if (explicit === "dark" || explicit === "light") {
      return explicit;
    }
    return window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }

  var toggle = document.querySelector("[data-theme-toggle]");
  if (toggle) {
    function syncThemeButton() {
      toggle.setAttribute("aria-pressed", String(currentTheme() === "dark"));
    }
    syncThemeButton();
    if (window.matchMedia) {
      window
        .matchMedia("(prefers-color-scheme: dark)")
        .addEventListener("change", syncThemeButton);
    }
    toggle.addEventListener("click", function () {
      var next = currentTheme() === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      syncThemeButton();
      try {
        localStorage.setItem(storageKey, next);
      } catch (err) {
        /* Storage may be unavailable in private browsing. */
      }
    });
  }

  var sidebarToggle = document.querySelector("[data-sidebar-toggle]");
  var sidebar = document.querySelector("[data-docs-sidebar]");
  if (sidebarToggle && sidebar) {
    var activePage = sidebar.querySelector('[aria-current="page"]');
    var mobile = window.matchMedia("(max-width: 860px)");
    function setMenu(open) {
      sidebar.classList.toggle("is-open", open);
      sidebarToggle.setAttribute("aria-expanded", String(open));
      if (open) {
        (activePage || sidebar.querySelector("a")).focus();
      }
    }

    sidebarToggle.addEventListener("click", function () {
      setMenu(!sidebar.classList.contains("is-open"));
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && sidebar.classList.contains("is-open")) {
        setMenu(false);
        sidebarToggle.focus();
      }
    });
    function closeOutside(event) {
      if (
        !sidebar.contains(event.target) &&
        !sidebarToggle.contains(event.target)
      ) {
        setMenu(false);
      }
    }
    document.addEventListener("click", closeOutside);
    document.addEventListener("focusin", closeOutside);
    mobile.addEventListener("change", function () {
      setMenu(false);
    });
    if (
      !mobile.matches &&
      activePage &&
      activePage.offsetTop > sidebar.clientHeight - 48
    ) {
      sidebar.scrollTop = activePage.offsetTop - sidebar.clientHeight / 2;
    }
  }

  var toc = document.querySelector(".doc-toc details");
  if (toc) {
    var compact = window.matchMedia("(max-width: 1080px)");
    function sizeContents() {
      toc.open = !compact.matches;
    }
    sizeContents();
    compact.addEventListener("change", sizeContents);
  }

  var copyButtons = document.querySelectorAll("[data-copy-target]");
  copyButtons.forEach(function (button) {
    var original = button.textContent;
    var restore;
    button.addEventListener("click", async function () {
      var target = document.getElementById(
        button.getAttribute("data-copy-target"),
      );
      if (!target) return;
      window.clearTimeout(restore);
      try {
        await navigator.clipboard.writeText(target.textContent.trim());
        button.textContent = button.getAttribute("data-copied-label");
      } catch (error) {
        var selection = window.getSelection();
        var range = document.createRange();
        range.selectNodeContents(target);
        selection.removeAllRanges();
        selection.addRange(range);
        button.textContent =
          root.lang === "zh-CN" ? "请手动复制" : "Copy manually";
      }
      restore = window.setTimeout(function () {
        button.textContent = original;
      }, 2000);
    });
  });
})();
