const { app, BrowserWindow, session } = require('electron');
const path = require('path');

const GROWTH_URL = 'https://grow-2epo.onrender.com/dashboard';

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

app.whenReady().then(() => {
  session.defaultSession.setPermissionRequestHandler((webContents, permission, callback) => {
    const url = webContents.getURL() || '';
    const allowed = ['media', 'mediaKeySystem', 'notifications', 'audioCapture'];
    if (allowed.includes(permission) && (url.includes('grow-2epo.onrender.com') || url.includes('livekit.cloud'))) {
      return callback(true);
    }
    return callback(false);
  });

  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
