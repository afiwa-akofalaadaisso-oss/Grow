const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('GrowthDesktop', {
  isElectron: true,
  printSilentReceipt: (html) => ipcRenderer.invoke('growth:print-silent', String(html || '')),
});
