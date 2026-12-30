const {contextBridge, ipcRenderer} = require('electron');

contextBridge.exposeInMainWorld('figgyDesktop', {
  openLink: url => ipcRenderer.invoke('figgy:open-link', url),
  openNumber: number => ipcRenderer.invoke('figgy:open-number', number),
  openPet: () => ipcRenderer.invoke('figgy:pet-open'),
  closePet: () => ipcRenderer.send('figgy:pet-close'),
  petState: state => ipcRenderer.send('figgy:pet-state', state),
  petLevel: level => ipcRenderer.send('figgy:pet-level', level),
  setDark: dark => ipcRenderer.send('figgy:dark', dark),
  onPetVisible: handler => { ipcRenderer.on('figgy:pet-visible', (_event, visible) => handler(visible)); },
  onPetCommand: handler => { ipcRenderer.on('figgy:pet-command', (_event, command) => handler(command)); },
});
