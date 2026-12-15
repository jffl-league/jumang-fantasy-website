/* PWA service worker registration and install button state controller. */
(function (root) {
  'use strict';

  function isStandalone(env) {
    const target = env || (typeof window !== 'undefined' ? window : null);
    if (!target) return false;
    const nav = target.navigator || {};
    if (nav.standalone === true || target.standalone === true) return true;

    const mm = typeof target.matchMedia === 'function' ? target.matchMedia.bind(target) : null;
    if (mm) {
      const modes = [
        '(display-mode: standalone)',
        '(display-mode: minimal-ui)',
        '(display-mode: fullscreen)',
      ];
      for (const query of modes) {
        try {
          if (mm(query).matches) return true;
        } catch (_err) {
          /* ignore unsupported media query */
        }
      }
    }

    const ref =
      target.referrer !== undefined
        ? target.referrer
        : typeof document !== 'undefined' && document
          ? document.referrer
          : '';
    return String(ref || '').startsWith('android-app://');
  }

  function isIosSafari(env) {
    const target = env || (typeof window !== 'undefined' ? window : null);
    if (!target) return false;
    const nav = target.navigator || {};
    const ua = String(target.userAgent || nav.userAgent || '');
    const platform = String(target.platform || nav.platform || '');
    const maxTouchPoints = Number(
      target.maxTouchPoints !== undefined ? target.maxTouchPoints : nav.maxTouchPoints || 0
    );

    const isIosDevice =
      /iPad|iPhone|iPod/.test(ua) || (platform === 'MacIntel' && maxTouchPoints > 1);
    if (!isIosDevice) return false;

    if (!/Safari/i.test(ua)) return false;
    if (/CriOS|FxiOS|EdgiOS|OPiOS|DuckDuckGo|MicroMessenger|Weibo|QQ\/|FBAN|FBAV/i.test(ua)) {
      return false;
    }
    return true;
  }

  function computeInstallState(opts) {
    const {
      standalone = false,
      installed = false,
      hasDeferredPrompt = false,
      iosSafari = false,
    } = opts || {};

    if (standalone || installed) {
      return { visible: false, mode: 'installed', label: '' };
    }
    if (hasDeferredPrompt) {
      return { visible: true, mode: 'native', label: '安装应用' };
    }
    if (iosSafari) {
      return { visible: true, mode: 'ios', label: '添加到主屏幕' };
    }
    return { visible: false, mode: 'unsupported', label: '' };
  }

  function registerServiceWorker() {
    if (typeof window === 'undefined' || typeof navigator === 'undefined') return;
    if (!('serviceWorker' in navigator)) return;
    const loc = window.location;
    if (!loc) return;
    const isSecure =
      loc.protocol === 'https:' || loc.hostname === 'localhost' || loc.hostname === '127.0.0.1';
    if (!isSecure) return;

    const doRegister = () => {
      navigator.serviceWorker.register('./sw.js').catch(() => {});
    };
    if (document.readyState === 'complete') doRegister();
    else window.addEventListener('load', doRegister, { once: true });
  }

  function openDialog(dialog) {
    if (!dialog) return;
    if (typeof dialog.showModal === 'function') {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.setAttribute('open', '');
    }
  }

  function closeDialog(dialog) {
    if (!dialog) return;
    if (typeof dialog.close === 'function') {
      if (dialog.open) dialog.close();
    } else {
      dialog.removeAttribute('open');
    }
  }

  function init() {
    if (typeof window === 'undefined' || typeof document === 'undefined') return null;

    registerServiceWorker();

    const btn = document.getElementById('pwa-install');
    const labelEl = document.getElementById('pwa-install-label');
    const iosDialog = document.getElementById('pwa-ios-dialog');
    const iosClose = document.getElementById('pwa-ios-close');

    let deferredPrompt = null;
    let installed = false;
    let currentState = computeInstallState({
      standalone: isStandalone(window),
      installed: false,
      hasDeferredPrompt: false,
      iosSafari: isIosSafari(window),
    });

    function sync() {
      currentState = computeInstallState({
        standalone: isStandalone(window),
        installed,
        hasDeferredPrompt: Boolean(deferredPrompt),
        iosSafari: isIosSafari(window),
      });
      if (!btn) return currentState;
      btn.hidden = !currentState.visible;
      if (currentState.visible) {
        if (labelEl) labelEl.textContent = currentState.label;
        btn.setAttribute(
          'aria-label',
          currentState.mode === 'ios'
            ? '查看添加到主屏幕步骤，将 JFFL 安装到桌面'
            : '安装 JFFL 应用到桌面或主屏幕'
        );
      }
      return currentState;
    }

    sync();

    window.addEventListener('beforeinstallprompt', (event) => {
      event.preventDefault();
      deferredPrompt = event;
      sync();
    });

    window.addEventListener('appinstalled', () => {
      installed = true;
      deferredPrompt = null;
      closeDialog(iosDialog);
      sync();
    });

    if (typeof window.matchMedia === 'function') {
      try {
        const mq = window.matchMedia('(display-mode: standalone)');
        const onDisplayChange = () => sync();
        if (typeof mq.addEventListener === 'function') {
          mq.addEventListener('change', onDisplayChange);
        } else if (typeof mq.addListener === 'function') {
          mq.addListener(onDisplayChange);
        }
      } catch (_err) {
        /* ignore matchMedia listener errors */
      }
    }

    if (btn) {
      btn.addEventListener('click', async () => {
        if (currentState.mode === 'native' && deferredPrompt) {
          const promptEvent = deferredPrompt;
          deferredPrompt = null;
          try {
            await promptEvent.prompt();
            const choice = await promptEvent.userChoice;
            if (choice && choice.outcome === 'accepted') {
              installed = true;
            }
          } catch (_err) {
            /* ignore dismissed or interrupted prompt */
          }
          sync();
          return;
        }
        if (currentState.mode === 'ios') {
          openDialog(iosDialog);
        }
      });
    }

    if (iosClose) {
      iosClose.addEventListener('click', () => closeDialog(iosDialog));
    }

    if (iosDialog) {
      iosDialog.addEventListener('click', (event) => {
        if (event.target === iosDialog) closeDialog(iosDialog);
      });
    }

    return { sync };
  }

  const api = { isStandalone, isIosSafari, computeInstallState, init };
  root.JFFLPwa = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', init, { once: true });
    } else {
      init();
    }
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
