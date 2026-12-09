/**
 * Hostel Helpdesk client helpers:
 * - Mobile navigation toggle
 * - Local timezone formatting for UTC timestamps
 * - Live SSE stream listener for real-time updates
 * - Photo preview & form loading states
 */

document.addEventListener("DOMContentLoaded", () => {
  // 1. Mobile navigation menu
  const menuBtn = document.getElementById("mobile-menu-btn");
  const mobileMenu = document.getElementById("mobile-menu");
  if (menuBtn && mobileMenu) {
    menuBtn.addEventListener("click", () => {
      const expanded = menuBtn.getAttribute("aria-expanded") === "true";
      menuBtn.setAttribute("aria-expanded", String(!expanded));
      mobileMenu.classList.toggle("hidden");
    });
  }

  // 2. Format UTC timestamps to user's local timezone while keeping clean server fallback
  const timeNodes = document.querySelectorAll("time.local-time[datetime]");
  if (timeNodes.length > 0 && typeof Intl !== "undefined") {
    const fmt = new Intl.DateTimeFormat(undefined, {
      month: "short",
      day: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
    timeNodes.forEach((el) => {
      const iso = el.getAttribute("datetime");
      if (!iso) return;
      const d = new Date(iso);
      if (!Number.isNaN(d.getTime())) {
        el.textContent = fmt.format(d);
        el.title = `UTC: ${iso}`;
      }
    });
  }

  // 3. Dismissible flash alerts
  document.querySelectorAll("[data-dismiss-alert]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const card = btn.closest("[role='alert']");
      if (card) card.remove();
    });
  });

  // 4. Photo file preview on request submission
  const photoInput = document.getElementById("photo-upload-input");
  const photoPreviewBox = document.getElementById("photo-preview-box");
  const photoPreviewImg = document.getElementById("photo-preview-img");
  const photoFileName = document.getElementById("photo-file-name");
  if (photoInput && photoPreviewBox && photoPreviewImg) {
    photoInput.addEventListener("change", () => {
      const file = photoInput.files && photoInput.files[0];
      if (!file) {
        photoPreviewBox.classList.add("hidden");
        return;
      }
      if (photoFileName) {
        photoFileName.textContent = `${file.name} (${Math.round(file.size / 1024)} KB)`;
      }
      const reader = new FileReader();
      reader.onload = (e) => {
        photoPreviewImg.src = String(e.target?.result || "");
        photoPreviewBox.classList.remove("hidden");
      };
      reader.readAsDataURL(file);
    });
  }

  // 5. Prevent accidental double-submits and show loading indicator
  document.querySelectorAll("form[data-loading-form]").forEach((form) => {
    form.addEventListener("submit", () => {
      const submitBtn = form.querySelector("button[type='submit']");
      if (submitBtn && !submitBtn.disabled) {
        submitBtn.classList.add("btn-loading");
        const loadingText = submitBtn.getAttribute("data-loading-text");
        if (loadingText) {
          submitBtn.dataset.originalText = submitBtn.innerHTML;
          submitBtn.textContent = loadingText;
        }
      }
    });
  });

  // 6. Real-time Server-Sent Events (SSE) for live workflow updates
  const liveContainer = document.body;
  const isAuthenticated = liveContainer.dataset.authenticated === "true";
  const currentTracking = liveContainer.dataset.trackingNumber || "";

  if (isAuthenticated && typeof EventSource !== "undefined") {
    const syncDot = document.getElementById("live-sync-dot");
    const syncLabel = document.getElementById("live-sync-label");
    let source;

    const connectStream = () => {
      source = new EventSource("/api/stream");

      source.addEventListener("connected", () => {
        if (syncDot) {
          syncDot.className = "h-2 w-2 rounded-full bg-emerald-500 animate-pulse";
        }
        if (syncLabel) {
          syncLabel.textContent = "Live sync";
        }
      });

      source.addEventListener("request_update", (event) => {
        try {
          const payload = JSON.parse(event.data || "{}");
          showLiveToast(payload, currentTracking);
        } catch {
          // Ignore malformed event payloads
        }
      });

      source.onerror = () => {
        if (syncDot) {
          syncDot.className = "h-2 w-2 rounded-full bg-amber-400";
        }
        if (syncLabel) {
          syncLabel.textContent = "Reconnecting…";
        }
      };
    };

    connectStream();

    window.addEventListener("beforeunload", () => {
      if (source) source.close();
    });
  }
});

function showLiveToast(payload, currentTracking) {
  const host = document.getElementById("live-toast-container");
  if (!host) return;

  const tracking = payload.tracking_number || "Request";
  const statusText = payload.status ? ` · Status: ${payload.status}` : "";
  const isCurrentPage = currentTracking && currentTracking === tracking;

  const toast = document.createElement("div");
  toast.className =
    "animate-slide-in pointer-events-auto flex items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-white px-4 py-3 text-sm shadow-lg";
  toast.setAttribute("role", "status");

  const msg = document.createElement("div");
  msg.className = "text-slate-800";
  msg.innerHTML = `<span class="font-semibold text-indigo-700">${escapeHtml(
    tracking
  )}</span> updated${escapeHtml(statusText)}`;

  const refreshBtn = document.createElement("button");
  refreshBtn.type = "button";
  refreshBtn.className =
    "rounded-lg bg-indigo-600 px-3 py-1 text-xs font-semibold text-white hover:bg-indigo-700 transition";
  refreshBtn.textContent = isCurrentPage ? "Refresh view" : "Reload";
  refreshBtn.addEventListener("click", () => window.location.reload());

  toast.appendChild(msg);
  toast.appendChild(refreshBtn);
  host.appendChild(toast);

  // Auto-refresh smoothly if user is actively viewing the updated request or staff/student list
  if (
    isCurrentPage ||
    window.location.pathname === "/staff" ||
    window.location.pathname === "/staff/" ||
    window.location.pathname === "/my-requests"
  ) {
    setTimeout(() => {
      // Only auto-reload if user isn't mid-typing in an input/textarea
      const activeTag = document.activeElement ? document.activeElement.tagName : "";
      if (!["INPUT", "TEXTAREA", "SELECT"].includes(activeTag)) {
        window.location.reload();
      }
    }, 1800);
  }
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}
