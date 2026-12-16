window.SpeechRecognition=class {
  start(){window.rec=this;this.onstart()}
  abort(){}
};
window.replies=[];
window.cancelCount=0;
Object.defineProperty(window,'speechSynthesis',{value:{
  speak:u=>replies.push(u.text),cancel:()=>cancelCount++
}});
window.say=text=>{
  rec.onspeechstart();
  rec.onresult({resultIndex:0,results:[{0:{transcript:text},isFinal:true}]});
};
