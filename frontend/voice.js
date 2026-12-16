// Recognition and synthesis stay in the evaluator's browser.
function setupVoice({send, currentTicket, invalidate, input}) {
  const byId = id => document.getElementById(id);
  const mic = byId('mic'), note = byId('voiceNote');
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const synth = window.speechSynthesis;
  const supported = !!(Recognition && synth && window.SpeechSynthesisUtterance);
  let active=false, recognizer, utterance, speaking=false, hearing=false;
  let candidate=null, timer=null, restart=null, lastHistory='', lastStatus='', locked=false;
  const show = text => note.textContent=text;
  const ready = () => show('Listening · Say “Review” to check the draft or “Confirm save” to submit.');
  function silence() {
    if (speaking) synth.cancel();
    speaking=false;
    utterance=null;
  }
  function interrupt() {
    clearTimeout(timer);
    timer=null;
    candidate=null;
    silence();
    invalidate();
  }
  function manualInterrupt() {
    const listening=hearing;
    hearing=false;
    interrupt();
    if(active && listening) {
      const old=recognizer;
      recognizer=null;
      old?.abort();
      clearTimeout(restart);
      restart=setTimeout(listen,350);
    }
    if(active) ready();
  }
  function off(message='Voice off · You can type instead.') {
    const pending=timer || hearing;
    active=false;
    hearing=false;
    clearTimeout(restart);
    interrupt();
    if (pending && !locked) send('stop');
    const old=recognizer;
    recognizer=null;
    old?.abort();
    mic.textContent='Start voice';
    mic.setAttribute('aria-pressed','false');
    show(message);
  }
  function speak(text) {
    if (!active || hearing || timer) return;
    silence();
    const reply = new SpeechSynthesisUtterance(text);
    utterance=reply;
    reply.lang='en-US';
    speaking=true;
    show('Speaking · Interrupt me at any time.');
    reply.onend=reply.onerror=e=>{
      if (reply!==utterance) return;
      speaking=false;
      if(e.type==='error') show('Audio unavailable. Read the reply below.');
      else ready();
    };
    synth.speak(reply);
  }
  function begin() {
    if (hearing || locked) return;
    const token=currentTicket();
    interrupt();
    candidate=token;
    hearing=true;
    send('speech-start');
    show('Listening to you…');
  }
  function finish(raw) {
    const text=raw.trim().replace(/[.!?]+$/, '')
      .replace(/([\w.+-]+)\s+(?:at|@)\s+([\w-]+)\s+(?:dot|\.)\s+([a-z]{2,})\b/gi,'$1@$2.$3');
    hearing=false;
    if (!text || input.value || text.length>500) {
      send('stop');
      show('Paused. Clear any typed message and try again.');
    } else if (/^confirm save$/i.test(text)) {
      if (!candidate) {
        send('review');
        show('Review the draft before confirming.');
      } else {
        const token=candidate;
        show('Saving in 2 seconds · Speak or press Stop to interrupt.');
        timer=setTimeout(()=>{
          timer=null;
          if (!active || hearing || input.value || document.hidden || Date.now()-lastUpdate>1200) return send('stop');
          send('spoken-save:'+token);
          show('Checking the result…');
        },2000);
      }
    } else if (/^(stop|wait|pause|hold on)$/i.test(text)) {
      send('stop');
      show('Paused · Say “Review” to continue.');
    } else if (/^(cancel( draft| it)?|don.t save( it)?|do not save( it)?)$/i.test(text)) {
      send('cancel');
    } else {
      send('ask:'+text);
      show('Heard “'+text+'”');
    }
    candidate=null;
  }
  function listen() {
    if (!active) return;
    const r=recognizer=new Recognition();
    r.lang='en-US';
    r.interimResults=true;
    r.continuous=true;
    r.onstart=()=>{if (r===recognizer && !speaking && !timer) ready()};
    r.onspeechstart=()=>{if (r===recognizer) begin()};
    r.onresult=e=>{
      if (r!==recognizer || locked) return;
      let text='', final=true;
      for(let i=e.resultIndex;i<e.results.length;i++){
        text+=e.results[i][0].transcript+' ';
        final=final && e.results[i].isFinal;
      }
      begin();
      if(final) finish(text);
      else show('Hearing “'+text.trim()+'”');
    };
    r.onerror=e=>{
      if(r!==recognizer || e.error==='no-speech') return;
      off(e.error==='not-allowed'?'Microphone blocked. Allow access in site settings or type below.':
        'Voice unavailable ('+e.error+'). Check your microphone and network or type below.');
    };
    r.onend=()=>{
      if(r!==recognizer || !active) return;
      if(hearing) finish('');
      restart=setTimeout(listen,350);
    };
    try { r.start() } catch { off('Cannot start the microphone. Try typing instead.') }
  }
  mic.onclick=()=>{
    if(active) return off();
    active=true;
    mic.textContent='End voice';
    mic.setAttribute('aria-pressed','true');
    show('Waiting for microphone access…');
    listen();
  };
  if(!supported) show('Voice unavailable here. Try Chrome or use text.');
  let lastUpdate=0;
  function update(state) {
    lastUpdate=Date.now();
    locked=state.locked;
    mic.disabled=!supported || (locked && !active);
    const history=JSON.stringify(state.history);
    const latest=state.history.at(-1);
    if(active && state.status==='Listening' && !hearing && !timer && !speaking) ready();
    if(active && history!==lastHistory && latest?.[0]==='Assistant') speak(latest[1]);
    else if(active && state.status!==lastStatus && state.busy &&
      ['Opening EspoCRM','Contacts · Opening form','Verifying saved record'].includes(state.status)){
      speak(state.status.replace('·',','));
    }
    lastHistory=history;
    lastStatus=state.status;
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden && active) off()});
  window.addEventListener('pagehide',()=>{if(active) off()});
  return {update,off,interrupt:manualInterrupt,blocked:()=>hearing||!!timer,playing:()=>speaking||hearing||!!timer};
}
