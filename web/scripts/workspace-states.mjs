import assert from "node:assert/strict";

import { appearance, settle } from "./screenshots-helpers.mjs";

async function approvalContrast(button) {
  return button.evaluate((element) => {
    const style = globalThis.getComputedStyle(element);
    const ctx = globalThis.document.createElement("canvas").getContext("2d");
    const luminance = (color) => {
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b] = Array.from(
        ctx.getImageData(0, 0, 1, 1).data,
        (byte) => {
          const x = byte / 255;
          return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
        },
      );
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const text = luminance(style.color),
      fill = luminance(style.backgroundColor);
    const ratio = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    const tokenLuminance = (key) =>
      luminance(style.getPropertyValue(key).trim());
    const border = tokenLuminance("--control-border");
    return {
      ratio: ratio(text, fill),
      control: Math.min(
        ratio(border, tokenLuminance("--sheet")),
        ratio(border, tokenLuminance("--paper")),
      ),
      focus: element.matches(":focus-visible") && style.outlineStyle !== "none",
      hover: element.matches(":hover"),
    };
  });
}

async function signature(page, base, planId) {
  await page.goto(
    `${base.origin}/#/approvals?plan=${encodeURIComponent(planId)}`,
  );
  const button = page.locator(
    `.approval-sheet[data-plan-id="${planId}"] .ui-button-destructive`,
  );
  await button.waitFor();
  assert.ok(await button.isEnabled(), "Use a fresh, unexpired demo fixture");
  const pairs = [];
  for (const palette of ["pencil", "ochre", "graphite"]) {
    await page.locator(".palette-control").selectOption(palette);
    for (const theme of ["light", "dark"]) {
      await appearance(page, "en", theme);
      await page.mouse.move(2, 2);
      await settle(page);
      const normal = await approvalContrast(button);
      await button.hover();
      const hover = await approvalContrast(button);
      assert.ok(hover.hover);
      await page.mouse.move(2, 2);
      await button.focus();
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
      const focus = await approvalContrast(button);
      assert.ok(
        focus.focus && !focus.hover,
        "Signature keeps a visible keyboard outline",
      );
      for (const [name, state] of Object.entries({ normal, hover, focus })) {
        assert.ok(
          state.ratio >= 4.5,
          `${palette} ${theme} ${name}: ${state.ratio}`,
        );
      }
      assert.ok(
        normal.control >= 3,
        `Control border contrast: ${palette} ${theme} ${normal.control}`,
      );
      pairs.push({
        control: normal.control,
        palette,
        theme,
        rest: normal.ratio,
        hover: hover.ratio,
        focus: focus.ratio,
      });
    }
  }
  await page.locator(".palette-control").selectOption("pencil");
  return pairs;
}

async function mobilePreferences(page) {
  const root = page.locator("html");
  const selects = page.locator(".preferences select");
  await page.locator(".copilot-trigger").focus();
  for (const [index, name, attribute, value] of [
    [0, "Palette", "data-palette", "graphite"],
    [1, "Theme", "data-theme", "dark"],
    [2, "Language", "lang", "zh"],
  ]) {
    const select = selects.nth(index);
    assert.equal(await select.getAttribute("aria-label"), name);
    const original = await select.inputValue();
    const previous = await root.getAttribute(attribute);
    await page.keyboard.press("Tab");
    const state = await select.evaluate((node) => {
      const box = node.parentElement;
      const style = globalThis.getComputedStyle(box);
      return {
        focused: node.matches(":focus-visible") && box.matches(":focus-within"),
        outlined:
          style.outlineStyle !== "none" &&
          Number.parseFloat(style.outlineWidth) > 0 &&
          style.outlineColor !== "rgba(0, 0, 0, 0)",
        overflow: style.overflowX,
        width: globalThis.document.documentElement.scrollWidth,
      };
    });
    assert.ok(state.focused && state.outlined, `${name} needs a keyboard ring`);
    // WebKit can include transparent native option text in the page width.
    assert.ok(
      ["clip", "hidden"].includes(state.overflow),
      `${name} must contain native option text`,
    );
    assert.equal(state.width, 390, `Overflow after focusing ${name}`);
    await select.click();
    await page.keyboard.press("Escape");
    for (const [option, expected] of [
      [value, value],
      [original, previous],
    ]) {
      await select.selectOption(option);
      await page.waitForFunction(
        ([key, next]) =>
          globalThis.document.documentElement.getAttribute(key) === next,
        [attribute, expected],
      );
      assert.equal(
        await root.evaluate((node) => node.scrollWidth),
        390,
        `Overflow after selecting ${name} ${option}`,
      );
    }
  }
}

async function navigation(page, base) {
  await page.goto(`${base.origin}/#/workbench`);
  await page.locator(".workbench-landing").waitFor();
  const group = page.locator('[data-nav-group="knowledgeGroup"] button');
  await group.click();
  assert.equal(await page.locator(".nav-item:visible").count(), 8);
  await page.setViewportSize({ width: 880, height: 768 });
  await page.locator('.sidebar[data-collapsed="true"]').waitFor();
  assert.equal(await page.locator(".nav-item:visible").count(), 11);
  await page.setViewportSize({ width: 1440, height: 900 });
  await group.click();
  for (const locale of ["en", "zh"]) {
    await appearance(page, locale, "light");
    for (const width of [881, 880, 768, 601, 600, 390, 320]) {
      await page.setViewportSize({ width, height: 844 });
      await page.locator(width <= 600 ? ".nav-open" : ".sidebar").waitFor();
      await page.evaluate(
        () =>
          new Promise((resolve) =>
            globalThis.requestAnimationFrame(() =>
              globalThis.requestAnimationFrame(resolve),
            ),
          ),
      );
      assert.equal(
        await page.locator("html").evaluate((node) => node.scrollWidth),
        width,
        `No overflow at ${locale} ${width}`,
      );
      assert.ok(
        await page
          .locator(".breadcrumb-current")
          .evaluate((node) => node.clientWidth > 0),
      );
      if (locale === "en" && width === 390) await mobilePreferences(page);
    }
  }
  await page.locator(".nav-open").click();
  await page.locator(".nav-drawer[open]").waitFor();
  assert.equal(await page.locator(".nav-item:visible").count(), 11);
  await page.keyboard.press("Escape");
  await page.locator(".nav-open:focus").waitFor();
  await page.locator(".copilot-trigger").click();
  await page.locator(".copilot-close:focus").waitFor();
  for (const key of ["Shift+Tab", "Tab", "Tab", "Shift+Tab"]) {
    await page.keyboard.press(key);
    assert.ok(
      await page
        .locator("#copilot-drawer")
        .evaluate((node) => node.contains(globalThis.document.activeElement)),
    );
  }
  await page.keyboard.press("Escape");
  await page.locator(".copilot-trigger:focus").waitFor();
}

async function evidence(page, base, fixture) {
  const rows = [];
  await page.goto(`${base.origin}/#/evidence`);
  await page
    .locator(".dataset-selector select")
    .selectOption(fixture.datasetId);
  await page.locator(".evidence-sample-row").first().waitFor();
  for (const [locale, width, height, minRows] of [
    ["zh", 1440, 900, 6],
    ["en", 1366, 768, 4],
    ["zh", 390, 844, 1],
  ]) {
    await page.setViewportSize({ width, height });
    await appearance(page, locale, "light");
    await settle(page);
    const metrics = await page
      .locator(".evidence-sample-row")
      .evaluateAll((nodes) => {
        const boxes = nodes.map((node) => node.getBoundingClientRect());
        return {
          start: boxes[0].top,
          full: boxes.filter(
            (box) =>
              box.height &&
              box.top >= 0 &&
              box.bottom <= globalThis.innerHeight,
          ).length,
        };
      });
    if (width === 1440)
      assert.ok(
        metrics.start <= 320,
        "At most 320 pixels before the first sample",
      );
    assert.ok(
      metrics.full >= minRows,
      `${locale} ${width}: ${metrics.full} rows`,
    );
    rows.push({ locale, width, height, ...metrics });
  }
  return rows;
}

export async function workspaceStates(page, base, fixture) {
  const contrast = await signature(page, base, fixture.planId);
  await navigation(page, base);
  const density = await evidence(page, base, fixture);
  return { contrast, navigation: "passed", density };
}
