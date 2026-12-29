const {contextBridge, ipcRenderer} = require('electron');

const listen = channel => handler => { ipcRenderer.on(channel, (_event, value) => handler(value)); };

contextBridge.exposeInMainWorld('figgyPet', {
  onState: listen('figgy:pet-state'),
  onLevel: listen('figgy:pet-level'),
  onPlace: listen('figgy:pet-place'),
  onMoved: listen('figgy:pet-moved'),
  onType: listen('figgy:pet-type'),
  onTyped: listen('figgy:pet-typed'),
  command: command => ipcRenderer.send('figgy:pet-command', command),
  touch: on => ipcRenderer.send('figgy:pet-touch', on),
  drag: on => ipcRenderer.send('figgy:pet-drag', on),
  typing: on => ipcRenderer.send('figgy:pet-typing', on),
  menu: () => ipcRenderer.send('figgy:pet-menu'),
});
