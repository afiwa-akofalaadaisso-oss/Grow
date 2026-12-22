const { app, BrowserWindow, session, ipcMain } = require('electron');
const path = require('path');

const GROWTH_URL = 'https://grow-2epo.onrender.com/dashboard';

// Autoriser l'audio WebRTC et LiveKit automatiquement dès le démarrage sans geste utilisateur
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');

function isTrustedOrigin(url) {
  const u = String(url || '').toLowerCase();
  return u.includes('grow-2epo.onrender.com') || u.includes('livekit.cloud');
}

function createWindow() {
  const iconPath = path.join(__dirname, '..', 'chat_grow', 'static', 'grow_icon_squircle_hd.png');
  const win = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 960,
    minHeight: 640,
    title: 'Growth',
    icon: iconPath,
    autoHideMenuBar: true,
    backgroundColor: '#ffffff',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  win.setMenuBarVisibility(false);
  win.loadURL(GROWTH_URL);
}

app.setName('Growth');
if (process.platform === 'win32') {
  app.setAppUserModelId('com.growth.pme');
}

app.whenReady().then(async () => {
  try {
    await session.defaultSession.clearCache();
  } catch (_) {}
  const allowedPerms = new Set(['media', 'mediaKeySystem', 'notifications', 'audioCapture', 'speaker-selection']);

  session.defaultSession.setPermissionCheckHandler((webContents, permission, requestingOrigin) => {
    const url = (webContents && webContents.getURL()) || requestingOrigin || '';
    return allowedPerms.has(permission) && isTrustedOrigin(url);
  });

  session.defaultSession.setPermissionRequestHandler((webContents, permission, callback) => {
    const url = (webContents && webContents.getURL()) || '';
    return callback(allowedPerms.has(permission) && isTrustedOrigin(url));
  });

  createWindow();

  ipcMain.handle('growth:print-silent', async (_event, htmlContent) => {
    if (!htmlContent || typeof htmlContent !== 'string') {
      return { ok: false, reason: 'empty' };
    }
    return await new Promise((resolve) => {
      const pWin = new BrowserWindow({
        show: false,
        width: 320,
        height: 600,
        webPreferences: {
          contextIsolation: true,
          nodeIntegration: false,
          sandbox: true,
        },
      });
      let settled = false;
      const done = (res) => {
        if (settled) return;
        settled = true;
        try { if (!pWin.isDestroyed()) pWin.close(); } catch (_) {}
        resolve(res);
      };
      pWin.webContents.once('did-finish-load', () => {
        setTimeout(() => {
          try {
            pWin.webContents.print(
              { silent: true, printBackground: true, margins: { marginType: 'none' } },
              (success, failureReason) => done({ ok: Boolean(success), reason: failureReason || '' })
            );
          } catch (e) {
            done({ ok: false, reason: String(e && e.message ? e.message : e) });
          }
        }, 250);
      });
      pWin.webContents.once('did-fail-load', (_e, _c, desc) => done({ ok: false, reason: desc || 'load_failed' }));
      pWin.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(htmlContent)).catch((e) => {
        done({ ok: false, reason: String(e && e.message ? e.message : e) });
      });
      setTimeout(() => done({ ok: false, reason: 'timeout' }), 12000);
    });
  });

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
