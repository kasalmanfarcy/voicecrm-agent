// Recognition and synthesis stay in the evaluator's browser.
function setupVoice({send, currentTicket, invalidate, input}) {
  const byId = id => document.getElementById(id);
  const mic = byId('mic'), note = byId('voiceNote');
  const mode = byId('audioMode');
  const speakers = () => mode.value === 'speaker';
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const synth = window.speechSynthesis;
  const supported = !!(Recognition && synth && window.SpeechSynthesisUtterance);
  let active=false, recognizer, utterance, speaking=false, hearing=false;
  let fragment="", endpoint=null, playbackTimeout=null, speechTimeout=null;
  let candidate=null, timer=null, restart=null, lastHistory='', lastStatus='', locked=false;
  let verb='save', networkRetries=0;
  const show = text => note.textContent=text;
  const ready = () => show('Listening · Say “Review” to check the action or “Confirm '+verb+'” to submit.');
  // Invalidate the instance before abort: browsers can deliver late final results.
  function suspend() {
    clearTimeout(restart);
    const old=recognizer;
    recognizer=null;
    old?.abort();
  }
  function resumeAfterPlayback() {
    if(!active || !speakers() || recognizer || locked) return;
    show('Resuming microphone…');
    clearTimeout(restart);
    restart=setTimeout(listen,450);
  }
  function silence() {
    clearTimeout(playbackTimeout);
    const cancel=speaking;
    speaking=false;
    utterance=null;
    if(cancel) synth.cancel();
  }
  function interrupt() {
    clearTimeout(endpoint);
    clearTimeout(speechTimeout);
    endpoint=null;
    fragment="";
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
    if(active && !recognizer) resumeAfterPlayback();
    else if(active) ready();
  }
  function off(message='Voice off · You can type instead.') {
    const pending=timer || hearing;
    active=false;
    hearing=false;
    clearTimeout(restart);
    interrupt();
    if (pending && !locked) send('stop');
    suspend();
    mode.disabled=false;
    mic.textContent='Start voice';
    mic.setAttribute('aria-pressed','false');
    show(message);
  }
  function speak(text) {
    if (!active || hearing || timer) return;
    silence();
    if(speakers()) suspend();
    const reply = new SpeechSynthesisUtterance(text);
    utterance=reply;
    reply.lang='en-US';
    speaking=true;
    show(speakers()?'Speaking · Mic paused. Press Stop to interrupt.':'Speaking · Interrupt me at any time.');
    reply.onend=reply.onerror=e=>{
      if (reply!==utterance) return;
      clearTimeout(playbackTimeout);
      speaking=false;
      utterance=null;
      if(locked) return show('Voice input paused · Check the result below.');
      if(speakers()) return resumeAfterPlayback();
      if(e.type==='error') show('Audio unavailable. Read the reply below.');
      else ready();
    };
    // Some browsers never fire onend after an audio device change.
    playbackTimeout=setTimeout(()=>{
      if(reply!==utterance) return;
      silence();
      if(speakers()) resumeAfterPlayback();
      else ready();
    }, Math.max(10000, text.length*125));
    try { synth.speak(reply) } catch { reply.onerror({type:'error'}) }
  }
  function armSpeechTimeout() {
    clearTimeout(speechTimeout);
    speechTimeout=setTimeout(()=>{
      if (!hearing) return;
      send('stop');
      manualInterrupt();
      show('I lost the end of that sentence. Please repeat it.');
    },15000);
  }
  function begin() {
    if (locked) return;
    if (hearing) return armSpeechTimeout();
    const token=currentTicket();
    interrupt();
    candidate=token;
    hearing=true;
    armSpeechTimeout();
    send('speech-start');
    show('Listening to you…');
  }
  function collect(raw) {
    clearTimeout(endpoint);
    const part=raw.trim().replace(/[.!?…]+$/, '');
    if (/^(stop|wait|pause|hold on|cancel( draft| it)?|don.t save( it)?|do not save( it)?)$/i.test(part)) {
      fragment="";
    }
    const text=(fragment+" "+part).trim();
    fragment="";
    endpoint=null;
    if (/\b(create|add|make|can you|could you|a new|named|called|change|change the|to|with|at|dot|would be|name is|number is|email is|and then|um+|uh+)$/i.test(text)) {
      fragment=text;
      show('Listening · '+text+'…');
      endpoint=setTimeout(()=>{
        fragment="";
        endpoint=null;
        finish(text);
      },1500);
      return;
    }
    finish(text);
  }
  function finish(raw) {
    clearTimeout(speechTimeout);
    const text=raw.trim().replace(/[.!?]+$/, '')
      .replace(/([\w.+-]+)\s+(?:at|@)\s+([\w-]+)\s+(?:dot|\.)\s+([a-z]{2,})\b/gi,'$1@$2.$3');
    hearing=false;
    if (!text || input.value || text.length>500) {
      send('stop');
      show('Paused. Clear any typed message and try again.');
    } else if (/^confirm (save|update|delete)$/i.test(text)) {
      if(text.toLowerCase()!=='confirm '+verb){
        send('review');
        show('Please review the action again.');
        candidate=null;
        return;
      }
      if (!candidate) {
        send('review');
        show('Review the draft before confirming.');
      } else {
        const token=candidate, action=verb;
        show('Confirming '+action+' in 2 seconds · Speak or press Stop to interrupt.');
        timer=setTimeout(()=>{
          timer=null;
          if (!active || hearing || input.value || document.hidden || Date.now()-lastUpdate>1200) return send('stop');
          send('spoken-'+action+':'+token);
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
    if (!active || recognizer || locked || (speakers() && speaking)) return;
    const r=recognizer=new Recognition();
    let settled='', uncertain=false;
    r.lang='en-US';
    r.interimResults=true;
    r.continuous=true;
    r.onstart=()=>{if (r===recognizer && !speaking && !timer && !hearing) ready()};
    r.onspeechstart=()=>{
      if (r!==recognizer) return;
      clearTimeout(endpoint);
      endpoint=null;
      begin();
    };
    r.onresult=e=>{
      if (r!==recognizer || locked) return;
      // resultIndex advances past finalized chunks even when interim
      // words follow them. Carry those chunks until the turn is complete.
      let interim='';
      for(let i=e.resultIndex;i<e.results.length;i++){
        const part=e.results[i][0].transcript.trim();
        if(e.results[i].isFinal) {
          const confidence=e.results[i][0].confidence;
          if(confidence>0 && confidence<0.65) uncertain=true;
          settled=(settled+' '+part).trim();
        }
        else interim+=' '+part;
      }
      begin();
      clearTimeout(endpoint);
      endpoint=null;
      if(settled && !interim) {
        const complete=settled;
        settled='';
        networkRetries=0;
        const lowConfidence=uncertain;
        uncertain=false;
        if(lowConfidence && /^confirm (?:save|update|delete)[.!?]*$/i.test(complete)){
          hearing=false;
          interrupt();
          send('review');
          show('I missed the confirmation. Please review and confirm again.');
          return;
        }
        collect(complete);
      } else show('Hearing “'+(fragment+' '+settled+interim).trim()+'”');
    };
    r.onerror=e=>{
      if(r!==recognizer || e.error==='no-speech') return;
      if(e.error==='network' && networkRetries<2 && !locked){
        hearing=false;
        interrupt();
        suspend();
        send('stop');
        show('Speech connection lost. Retrying the microphone…');
        restart=setTimeout(listen,1000 * 2**networkRetries++);
        return;
      }
      off(e.error==='not-allowed'?'Microphone blocked. Allow access in site settings or type below.':
        'Voice unavailable ('+e.error+'). Check your microphone and network or type below.');
    };
    r.onend=()=>{
      if(r!==recognizer || !active) return;
      recognizer=null;
      if(hearing && !endpoint) {
        // An aborted interim result must never authorize a pending action.
        hearing=false;
        interrupt();
        send('stop');
        show('I missed the end. Please repeat that.');
      }
      restart=setTimeout(listen,350);
    };
    try { r.start() } catch { off('Cannot start the microphone. Try typing instead.') }
  }
  mic.onclick=()=>{
    if(active) return off();
    networkRetries=0;
    active=true;
    mode.disabled=true;
    mic.textContent='End voice';
    mic.setAttribute('aria-pressed','true');
    show('Waiting for microphone access…');
    listen();
  };
  if(!supported) show('Voice unavailable here. Try Chrome or use text.');
  let lastUpdate=0;
  function update(state) {
    lastUpdate=Date.now();
    const unlocked=locked && !state.locked;
    verb=({update:'update',delete:'delete'})[state.operation]||'save';
    locked=state.locked;
    if(unlocked && active && !recognizer && !speaking) listen();
    mic.disabled=!supported || (locked && !active);
    const history=JSON.stringify(state.history);
    const latest=state.history.at(-1);
    if(active && state.status==='Listening' && recognizer && !hearing && !timer && !speaking) ready();
    if(active && history!==lastHistory && latest?.[0]==='Assistant') speak(latest[1]);
    else if(active && state.status!==lastStatus && state.busy &&
      ['Opening EspoCRM','Contacts · Opening form','Verifying saved record','Searching Contacts'].includes(state.status)){
      if(!speaking) speak(({
        'Opening EspoCRM':'I’m opening EspoCRM.',
        'Contacts · Opening form':'I’m opening the new contact form.',
        'Verifying saved record':'I’m checking the saved record.',
        'Searching Contacts':'I’m looking for that name in Contacts.'
      })[state.status]);
    }
    lastHistory=history;
    lastStatus=state.status;
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden && active) off()});
  window.addEventListener('pagehide',()=>{if(active) off()});
  return {update,off,interrupt:manualInterrupt,blocked:()=>hearing||!!timer,playing:()=>speaking||hearing||!!timer};
}
