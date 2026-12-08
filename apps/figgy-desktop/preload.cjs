const {contextBridge, ipcRenderer} = require('electron');

contextBridge.exposeInMainWorld('figgyDesktop', {
  openLink: url => ipcRenderer.invoke('figgy:open-link', url),
  openNumber: number => ipcRenderer.invoke('figgy:open-number', number),
});
