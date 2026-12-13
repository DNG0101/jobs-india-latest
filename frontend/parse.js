// Only verified public partition bytes reach this dedicated worker.
self.onmessage=event=>{
  try{
    self.postMessage(JSON.parse(new TextDecoder().decode(event.data)));
  }catch{
    self.postMessage(null);
  }
};
