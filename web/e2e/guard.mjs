// Install before the first page so the initial document and lazy chunks are covered.
export async function observe(context, baseURL, result) {
  const issue = (kind, details) => result.findings.push({ kind, ...details });
  context.on("page", (page) => {
    page.on("framenavigated", (frame) => {
      if (frame === page.mainFrame() && result.routes.at(-1) !== frame.url())
        result.routes.push(frame.url());
    });
  });
  context.on("console", (message) => {
    if (message.type() === "error") {
      issue("console.error", {
        message: message.text(),
        location: message.location(),
        page: message.page()?.url(),
      });
    }
  });
  context.on("weberror", (error) => {
    issue("pageerror", {
      message: error.error().stack ?? error.error().message,
      page: error.page()?.url(),
    });
  });
  context.on("request", (request) => {
    if (new URL(request.url()).origin !== baseURL)
      issue("external-request", { url: request.url() });
  });
  context.on("response", (response) => {
    // Redirect hops can skip Playwright routing. Record the destination at the source.
    const location = response.headers().location;
    if (response.status() >= 300 && response.status() < 400 && location) {
      const target = new URL(location, response.url());
      if (target.origin !== baseURL)
        issue("external-redirect", {
          url: response.url(),
          target: target.href,
        });
    }

    if (response.status() >= 500)
      issue("http5xx", {
        status: response.status(),
        url: response.url(),
        method: response.request().method(),
      });
  });
  context.on("requestfailed", (request) => {
    result.failedRequests.push({
      method: request.method(),
      url: request.url(),
      message: request.failure()?.errorText,
    });
  });
  await context.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin === baseURL) return route.continue();
    await route.abort("blockedbyclient");
  });
  await context.routeWebSocket("**/*", (ws) => {
    if (new URL(ws.url()).origin === baseURL.replace("http:", "ws:")) {
      ws.connectToServer();
    } else {
      issue("external-websocket", { url: ws.url() });
      ws.close();
    }
  });
}
