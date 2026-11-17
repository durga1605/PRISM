let deferredPrompt = null;

function registerServiceWorker() {
  if (!("serviceWorker" in navigator)) {
    console.log("Service Worker is not supported.");
    return;
  }

  window.addEventListener("load", function () {
    navigator.serviceWorker
      .register("/service-worker.js", {
        scope: "/",
      })
      .then(function (registration) {
        console.log(
          "Service Worker registered successfully:",
          registration.scope,
        );
      })
      .catch(function (error) {
        console.error("Service Worker registration failed:", error);
      });
  });
}

function initPWAInstall() {
  const installBtn = document.getElementById("installBtn");

  if (!installBtn) {
    console.error("Install button not found.");
    return;
  }

  // Hide initially.
  // It will be shown only when the browser says
  // the application is installable.
  installBtn.classList.add("d-none");

  window.addEventListener("beforeinstallprompt", function (event) {
    console.log("🔥 beforeinstallprompt fired");

    // Prevent automatic browser prompt
    event.preventDefault();

    // Save the event for the button click
    deferredPrompt = event;

    // Show install button
    installBtn.classList.remove("d-none");
  });

  installBtn.addEventListener("click", async function () {
    console.log("Install button clicked.");

    if (!deferredPrompt) {
      console.log("Install prompt is not available.");

      alert(
        "The app is not currently available for installation. " +
          "Please check that the site is running on HTTPS and that the PWA requirements are satisfied.",
      );

      return;
    }

    // Show browser install prompt
    deferredPrompt.prompt();

    // Wait for user's response
    const { outcome } = await deferredPrompt.userChoice;

    console.log("Install result:", outcome);

    // Clear the saved event
    deferredPrompt = null;

    // Hide button
    installBtn.classList.add("d-none");
  });

  window.addEventListener("appinstalled", function () {
    console.log("✅ PRISM PWA installed successfully.");

    deferredPrompt = null;

    installBtn.classList.add("d-none");
  });
}

function initPWA() {
  console.log("Initializing PWA...");

  registerServiceWorker();
  initPWAInstall();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initPWA);
} else {
  initPWA();
}
