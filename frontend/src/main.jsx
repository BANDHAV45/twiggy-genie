import React, { useState, useEffect, useRef, useCallback } from 'react';
import { createRoot } from 'react-dom/client';
import { api, signIn, streamEvents, money } from './api.js';
import './style.css';

const CITIES = ['Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune'];
const DIETS = [
  ['veg', 'Vegetarian'], ['jain', 'Jain'], ['eggetarian', 'Eggetarian'], ['nonveg', 'Non-vegetarian'],
];
const ALLERGENS = [
  ['peanut','Peanuts'], ['tree_nut','Tree nuts'], ['dairy','Dairy'], ['gluten','Gluten'],
  ['egg','Egg'], ['soy','Soy'], ['shellfish','Shellfish'],
];
const PHASES = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED'];
const STATUS = {PLACED:'Order placed',ACCEPTED:'Restaurant accepted',PREPARING:'Preparing your food',
  OUT_FOR_DELIVERY:'Out for delivery',DELIVERED:'Delivered',CANCELLED:'Cancelled'};
const TOOL_LABELS = {
  get_restrictions:'Checking food restrictions', add_restrictions:'Saving food restrictions',
  search_restaurants:'Finding matching dishes', get_menu:'Reading restaurant menu',
  add_to_cart:'Adding to your cart', view_cart:'Reading your cart',
  update_cart:'Updating quantity', remove_from_cart:'Removing an item',
  preview_order:'Preparing secure checkout', place_order:'Placing confirmed order',
  track_order:'Checking delivery status', cancel_order:'Cancelling order',
};
const labels = Object.fromEntries([...DIETS, ...ALLERGENS]);
const foodHero = import.meta.env.BASE_URL + 'food-hero.webp';
const id = () => globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
const firstName = (profile) => (profile?.name && !profile.name.startsWith('Evaluation User')) ? profile.name.split(' ')[0] : 'there';
const listItems = cart => Array.isArray(cart?.items) ? cart.items : [];
const tokenKey = 'twiggy-genie-session';

function Logo({ compact = false }) {
  return <div className={'logo ' + (compact ? 'compact' : '')}>
    <div className="brand-mark" aria-hidden="true"><span>✳</span></div>
    {!compact && <div className="brand-text">twiggy<span>genie</span><small>YOUR FOOD COMPANION</small></div>}
  </div>;
}

function Health({ state }) {
  return <span className={`health ${state}`}><i />{state === 'online' ? 'Commerce online' : state === 'offline' ? 'Backend offline' : 'Connecting'}</span>;
}

function AuthScreen({ onLogin, health }) {
  const [mode, setMode] = useState('demo');
  const [fields, setFields] = useState({name:'',email:'',password:'',address:'',city:'Bengaluru',diet:'veg',allergens:[],budget:'500'});
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const field = (key, value) => setFields(old => ({...old,[key]:value}));
  function toggleAllergen(value) {
    setFields(old => ({...old,allergens:old.allergens.includes(value) ? old.allergens.filter(a => a!==value) : [...old.allergens,value]}));
  }
  async function submit(event) {
    event.preventDefault();
    if (pending) return;
    setPending(true); setError('');
    try {
      const token = await signIn({...fields,budget:Number(fields.budget)},mode);
      const profile = await api('/api/auth/me',{token});
      onLogin(token,profile);
    } catch(e) { setError(e.message || 'Could not sign in. Check the backend connection.'); }
    finally { setPending(false); }
  }
  const needsProfile = mode !== 'login';
  return <main className="auth-page">
    <section className="auth-showcase" style={{backgroundImage:`linear-gradient(180deg,rgba(35,23,20,.04),rgba(35,23,20,.88)), url("${foodHero}")`}}>
      <div className="auth-brand"><Logo /></div>
      <div className="auth-pitch">
        <span className="eyebrow light"><i /> THE FOOD ORDERING ASSISTANT</span>
        <h1>Good food.<br/>Your rules.</h1>
        <p>Tell Genie what you crave. Set your dietary needs, budget and delivery time. Review every order before it's placed.</p>
      </div>
    </section>
    <section className="auth-side">
      <div className="auth-top"><Logo /><Health state={health} /></div>
      <div className="auth-card">
        <div className="auth-intro"><h2>{mode==='demo'?'Make Genie yours':mode==='login'?'Welcome back':'Create your account'}</h2>
          <p>{mode==='demo'?'Start with a fresh demo profile and explore simulated ordering.':mode==='login'?'Sign in to your Twiggy account.':'Set your preferences once. They follow you into every conversation.'}</p></div>
        <div className="auth-tabs" role="group" aria-label="Sign-in options">
          {[['demo','Try demo'],['login','Sign in'],['signup','Sign up']].map(([key,label])=><button key={key} type="button" className={mode===key?'selected':''} onClick={()=>{setMode(key);setError('');}} disabled={pending}>{label}</button>)}
        </div>
        <form onSubmit={submit} className="auth-form">
          {mode==='signup' && <label>Full name<input autoComplete="name" required maxLength={100} value={fields.name} onChange={e=>field('name',e.target.value)} placeholder="Your name"/></label>}
          {mode!=='demo' && <>
            <label>Email<input type="email" autoComplete="email" required value={fields.email} onChange={e=>field('email',e.target.value)} placeholder="you@example.com"/></label>
            <label>Password<input type="password" autoComplete={mode==='signup'?'new-password':'current-password'} required minLength={mode==='signup'?8:1} value={fields.password} onChange={e=>field('password',e.target.value)} placeholder="Enter password"/></label>
          </>}
          {needsProfile && <>
            <div className="form-row">
              <label>Delivery city<select value={fields.city} onChange={e=>field('city',e.target.value)}>{CITIES.map(city=><option key={city}>{city}</option>)}</select></label>
              <label>Default budget (₹)<input type="number" inputMode="numeric" min="1" max="100000" required value={fields.budget} onChange={e=>field('budget',e.target.value)}/></label>
            </div>
            {mode==='signup' && <label>Delivery address<input autoComplete="street-address" required value={fields.address} onChange={e=>field('address',e.target.value)} placeholder="Street, neighbourhood" maxLength={500}/></label>}
            <fieldset><legend>Dietary preference</legend><div className="choice-grid">{DIETS.map(([value,label])=><button key={value} type="button" aria-pressed={fields.diet===value} className={'choice '+(fields.diet===value?'chosen':'')} onClick={()=>field('diet',value)}>{fields.diet===value?'✓ ':''}{label}</button>)}</div></fieldset>
            <fieldset><legend>Ingredients to avoid</legend><div className="chip-list">{ALLERGENS.map(([value,label])=><button key={value} type="button" aria-pressed={fields.allergens.includes(value)} className={'allergen-chip '+(fields.allergens.includes(value)?'chosen':'')} onClick={()=>toggleAllergen(value)}>{fields.allergens.includes(value)?'✓ ':''}{label}</button>)}</div></fieldset>
          </>}
          {error && <div role="alert" className="error-box">{error}</div>}
          <button type="submit" className="primary wide" disabled={pending}>{pending?'Connecting…':mode==='demo'?'Start ordering':mode==='login'?'Sign in':'Create account'}<span aria-hidden="true">→</span></button>
        </form>
        <p className="auth-foot">Demo orders are simulated. Genie will always ask before placing an order in this chat.</p>
      </div>
    </section>
  </main>;
}

function TraceList({ traces = [], metrics, pending }) {
  if (!traces.length && !pending) return null;
  return <div className="trace-list">
    <div className="trace-heading"><span className={pending?'pulse':''}>✳</span>{pending?'Working through MCP':'Tool activity'}{metrics && <small>{metrics.tool_calls} calls · {(metrics.latency_ms/1000).toFixed(1)}s</small>}</div>
    {traces.map((trace,index)=><details key={`${index}-${trace.tool_name}`} className={'trace '+(trace.success?'ok':'blocked')}>
      <summary><span className="trace-icon" aria-hidden="true">{trace.success?'✓':'!'}</span><span>{TOOL_LABELS[trace.tool_name]||trace.tool_name}</span><small>{trace.success?`${Math.round(trace.latency_ms||0)} ms`:trace.outcome_unknown?'Unknown':'Blocked'}</small></summary>
      <div className="trace-detail"><code>{trace.tool_name}</code>{trace.error_code&&<span className="trace-error">{trace.error_code}</span>}<pre>{JSON.stringify(trace.arguments||{},null,2)}</pre></div>
    </details>)}
    {pending && <div className="trace waiting"><span className="spinner" /><span>Waiting for the next step…</span></div>}
  </div>;
}

function SafeText({ text }) {
  return <div className="reply-text">{String(text || '').split('\n').map((line,index)=>
    <div key={index}>{line ? line.split(/(\*\*[^*]+\*\*)/g).map((part,k)=>part.startsWith('**') && part.endsWith('**')?<strong key={k}>{part.slice(2,-2)}</strong>:<React.Fragment key={k}>{part}</React.Fragment>) : <span className="line-gap"/>}</div>)}</div>;
}

function Message({ message, speak }) {
  if (message.role==='user') return <div className="user-message"><div>{message.text}</div><small>You</small></div>;
  return <div className="assistant-message">
    <div className="assistant-icon">✳</div>
    <div className="assistant-content">
      <div className="message-byline"><strong>Genie</strong>{message.pending?<small>Thinking</small>:message.status==='approval_required'?<small className="approval-label">Approval needed</small>:null}</div>
      <TraceList traces={message.traces} metrics={message.metrics} pending={message.pending}/>
      {message.text&&<SafeText text={message.text}/>}
      {!message.pending&&message.text&&window.speechSynthesis&&<button className="text-action" onClick={()=>speak(message.text)} title="Read reply aloud">◖ Listen</button>}
    </div>
  </div>;
}

function Welcome({ profile, onPrompt, disabled }) {
  const budget = Math.min(Number(profile.budget)||500,300);
  const prompts = [
    ['Make it spicy',`Find spicy food under ₹${budget} that arrives in 30 minutes.`,'Hot picks · budget'],
    ['Comfort dinner',`Suggest ${profile.diet==='jain'?'Jain-friendly':'vegetarian'} dinner under ₹${budget}.`,'Personalised suggestions'],
    ['Surprise me',`Order something delicious under ₹${budget} based on my food preferences.`,'Review before ordering'],
    ['My cart','Show my current cart.','Check your items'],
  ];
  return <div className="welcome">
    <div className="hero" style={{backgroundImage:`linear-gradient(90deg, rgba(41,24,18,.91) 0%,rgba(41,24,18,.72) 43%,rgba(41,24,18,.1) 100%),url("${foodHero}")`}}>
      <div className="hero-copy"><span className="hero-greeting">HELLO, {firstName(profile).toUpperCase()}</span><h1>What's<br/>cooking?</h1><p>Tell me what you're craving. I'll find food that fits your rules.</p></div>
    </div>
    <div className="suggestion-title"><h2>Start with a craving</h2><span>Choose a prompt or type your own</span></div>
    <div className="prompt-grid">{prompts.map(([title,prompt,subtitle],index)=><button className="prompt" key={title} disabled={disabled} onClick={()=>onPrompt(prompt)}>
      <span className={`prompt-symbol s${index}`}>{['↗','◇','✳','▤'][index]}</span>
      <div><strong>{title}</strong><small>{subtitle}</small></div><span className="prompt-arrow">↗</span>
    </button>)}</div>
  </div>;
}

function Sidebar({ profile, allergens, health, newChat, logout, busy, mobile, setMobile }) {
  const budget=money(profile.budget);
  return <aside className="sidebar">
    <Logo/>
    <button className="new-chat" onClick={newChat} disabled={busy}><span>＋</span> New conversation</button>
    <nav className="side-nav" aria-label="Workspace">
      <button className={mobile==='chat'?'active':''} onClick={()=>setMobile('chat')}><span>✳</span> Genie chat</button>
      <button className={mobile==='cart'?'active':''} onClick={()=>setMobile('cart')}><span>▤</span> Cart & order</button>
    </nav>
    <section className="preferences">
      <div className="section-label">YOUR PREFERENCES</div>
      <div className="pref-row"><span>Delivery city</span><strong>{profile.city}</strong></div>
      <div className="pref-row"><span>Diet</span><strong>{labels[profile.diet]||profile.diet}</strong></div>
      <div className="pref-row"><span>Default budget</span><strong>{budget}</strong></div>
      <div className="section-label allergy-label">ACTIVE FOOD RESTRICTIONS</div>
      <div className="restriction-chips">{allergens.length?allergens.map(a=><span key={a}>⊘ {labels[a]||a}</span>):<span className="no-restrictions">None declared</span>}</div>
      <p className="pref-note">Add restrictions in chat. Genie cannot remove them for you.</p>
    </section>
    <div className="sidebar-bottom">
      <div className="status-card"><Health state={health}/><a href="/docs" target="_blank" rel="noreferrer">API documentation ↗</a><span>12 authenticated MCP tools</span></div>
      <div className="account"><div className="account-avatar">{(profile.name||'G').slice(0,1).toUpperCase()}</div><div><strong>{profile.name||'Your account'}</strong><small>{profile.email||'Authenticated session'}</small></div><button onClick={logout} title="Sign out" aria-label="Sign out">↗</button></div>
    </div>
  </aside>;
}

function OrderTracking({ order, tracking, trackError, onTrack, retry }) {
  const [orderId,setOrderId]=useState('');
  const stage=PHASES.indexOf(order?.status);
  return <section className="tracking-section">
    <div className="panel-heading"><h3>Delivery tracking</h3>{tracking&&<span className="live-dot"><i/> Live</span>}</div>
    {order ? <>
      <div className="order-summary"><span>{STATUS[order.status]||order.status}</span><strong>{money(order.total)}</strong></div>
      <div className="order-id" title={order.id}>Order {order.id?.slice(0,8)}… <button title="Copy order ID" onClick={()=>navigator.clipboard?.writeText(order.id).catch(()=>{})}>Copy ID</button></div>
      {order.status==='CANCELLED'?<div className="warning-box">This order was cancelled.</div>:<ol className="timeline">{PHASES.map((status,index)=><li key={status} className={index<=stage?'done':index===stage+1?'next':''}><span>{index<=stage?'✓':''}</span><div>{STATUS[status]}{index===stage&&<small>Current status</small>}</div></li>)}</ol>}
      {trackError&&<div className="error-box">{trackError} <button className="text-action" onClick={retry}>Reconnect</button></div>}
    </>:<div className="tracking-empty">Place an order to follow its progress here.</div>}
    <form className="track-form" onSubmit={e=>{e.preventDefault();if(orderId.trim())onTrack(orderId.trim());}}>
      <input aria-label="Order ID to track" placeholder="Enter an order ID" value={orderId} onChange={e=>setOrderId(e.target.value)} maxLength={64}/><button disabled={!orderId.trim()} type="submit">Track</button>
    </form>
    {!order&&trackError&&<div className="error-box" role="alert">{trackError}</div>}
  </section>;
}

function CartPanel({ cart, cartError, preview, approvalStage, busy, send, order, tracking, trackError, onTrack, retry, refresh }) {
  const items=listItems(cart);
  const total=cart?.total??0;
  const warnings=cart?.warnings||[];
  const quantity=(item,n)=>send(`${n<item.quantity?'Reduce':'Increase'} ${item.dish_name} in my cart to quantity ${n} (dish ID ${item.dish_id}).`);
  return <aside className="cart-panel">
    <div className="panel-heading cart-top"><div><span className="section-label">YOUR ORDER</span><h2>Cart <span className="count">{cart?.total_quantity??0}</span></h2></div><button className="icon-button" title="Refresh cart" aria-label="Refresh cart" onClick={refresh} disabled={busy}>↻</button></div>
    {cartError&&<div className="error-box" role="alert">{cartError}</div>}
    {items.length ? <>
      <div className="restaurant"><span className="store-icon">▦</span><div><strong>{cart.restaurant_name||'Restaurant'}</strong>{cart.eta_minutes!=null&&<small>Estimated {cart.eta_minutes} min delivery</small>}</div></div>
      <div className="cart-items">{items.map(item=><div className="cart-item" key={item.dish_id}>
        <div className="item-main"><strong>{item.dish_name||'Dish'}</strong><small>{money(item.unit_price)} each</small>{item.allergens?.length>0&&<small className="ingredient">Contains {item.allergens.map(a=>labels[a]||a).join(', ')}</small>}</div>
        <div className="item-controls"><strong>{money(item.subtotal)}</strong><div className="quantity"><button aria-label={`Decrease ${item.dish_name}`} onClick={()=>quantity(item,Math.max(0,item.quantity-1))} disabled={busy}>−</button><span>{item.quantity}</span><button aria-label={`Increase ${item.dish_name}`} onClick={()=>quantity(item,item.quantity+1)} disabled={busy||item.quantity>=99}>+</button></div></div>
      </div>)}</div>
      <div className="total-row"><span>Cart total</span><strong>{money(total)}</strong></div>
    </>:<div className="empty-cart"><span>▤</span><strong>Your cart is empty</strong><p>Ask Genie to find a dish and add it to your cart.</p></div>}
    {warnings.map((warning,index)=><div className="warning-box" key={index}>⚠ {warning}</div>)}
    {preview ? <div className="checkout-card"><div className="checkout-heading"><span>✓</span><strong>{approvalStage==='second'?'Second approval needed':'Ready for your review'}</strong></div>
      <div className="checkout-total">{money(preview.total)}</div>
      <small>{preview.eta_minutes!=null?`${preview.eta_minutes} min estimated delivery`:'Review your order in chat'}</small>
      {preview.requires_reconfirmation&&<p>Orders above ₹2,000 require two separate confirmations.</p>}
      <button className="primary wide" disabled={busy} onClick={()=>send('yes')}>{approvalStage==='second'?'Confirm again':'Confirm order'}<span>→</span></button>
      <button className="secondary wide" disabled={busy} onClick={()=>send('No, do not place the order.')}>Do not place order</button>
    </div>:<button className="primary wide review-button" disabled={busy||!items.length} onClick={()=>send('checkout')}>Review order <span>→</span></button>}
    <div className="secure-note"><span>◉</span> Explicit approval required before ordering.</div>
    <OrderTracking order={order} tracking={tracking} trackError={trackError} onTrack={onTrack} retry={retry}/>
  </aside>;
}

function Workspace({ token, profile, logout, health }) {
  const [messages,setMessages]=useState([]);
  const [conversationId,setConversationId]=useState(null);
  const [input,setInput]=useState('');
  const [busy,setBusy]=useState(false);
  const [cart,setCart]=useState(null);
  const [cartError,setCartError]=useState('');
  const [preview,setPreview]=useState(null);
  const [approvalStage,setApprovalStage]=useState(null);
  const [allergens,setAllergens]=useState(profile.allergens||[]);
  const [order,setOrder]=useState(null);
  const [tracking,setTracking]=useState(false);
  const [trackError,setTrackError]=useState('');
  const [trackNonce,setTrackNonce]=useState(0);
  const [mobile,setMobile]=useState('chat');
  const [listening,setListening]=useState(false);
  const busyRef=useRef(false);
  const requestRef=useRef(null);
  const cartRead=useRef(0);
  const active=useRef(true);
  const bottom=useRef(null);
  const inputRef=useRef(null);
  const micRef=useRef(null);

  const refreshCart=useCallback(async()=>{
    const revision=++cartRead.current;
    try {
      const data=await api('/api/agent/cart',{token});
      if(!active.current||revision!==cartRead.current)return;
      setCart(data);setCartError('');
      if(Array.isArray(data.additional_allergens))setAllergens(old=>[...new Set([...old,...data.additional_allergens])].sort());
    } catch(e){if(active.current&&revision===cartRead.current)setCartError(e.message);}
  },[token]);
  useEffect(()=>{
    active.current=true;refreshCart();
    return()=>{active.current=false;requestRef.current?.abort();micRef.current?.abort?.();window.speechSynthesis?.cancel();};
  },[refreshCart]);
  useEffect(()=>{bottom.current?.scrollIntoView({behavior:'smooth',block:'end'});},[messages,busy]);

  async function send(text) {
    text=String(text||'').trim();
    if(!text||busyRef.current)return;
    busyRef.current=true;setBusy(true);setMobile('chat');setInput('');
    setPreview(null);setApprovalStage(null);
    const messageId=id(),controller=new AbortController();
    requestRef.current=controller;
    setMessages(old=>[...old,{id:id(),role:'user',text},{id:messageId,role:'assistant',text:'',pending:true,traces:[]}]);
    const update=patch=>{if(active.current)setMessages(old=>old.map(message=>message.id===messageId?{...message,...patch}:message));};
    let terminal=false;
    const liveTraces=[];
    try{
      await streamEvents('/api/agent/chat/stream',{token,method:'POST',body:{message:text,conversation_id:conversationId},signal:controller.signal,onEvent:(event,data)=>{
        if(!active.current)return;
        if(event==='tool'){
          liveTraces.push(data);update({traces:[...liveTraces]});
          if(data.success&&['add_to_cart','remove_from_cart','update_cart','place_order'].includes(data.tool_name))refreshCart();
        } else if(event==='result'){
          terminal=true;setConversationId(data.conversation_id);
          update({text:data.message,status:data.status,metrics:data.metrics,traces:data.tool_traces||liveTraces,pending:false});
          setAllergens(data.effective_allergens||profile.allergens||[]);
          const awaiting=data.status==='approval_required'&&data.preview;
          setPreview(awaiting?data.preview:null);setApprovalStage(awaiting?data.approval_stage:null);
          if(data.cart)setCart(data.cart);
          if(data.order?.id)setOrder(data.order);
        } else if(event==='error'){
          terminal=true;update({text:data.message||'Genie could not finish this request.',status:'failed',pending:false});
        }
      }});
      if(!terminal)throw new Error('The stream ended without a final result.');
    }catch(e){
      if(e.name!=='AbortError'&&active.current){
        update({text:`${e.message} Check your cart or orders before retrying.`,status:'failed',pending:false});
      }
    }finally{
      if(active.current){setBusy(false);if(requestRef.current===controller)requestRef.current=null;refreshCart();}
      busyRef.current=false;
    }
  }

  useEffect(()=>{
    if(!order?.id||['DELIVERED','CANCELLED'].includes(order.status)){setTracking(false);return;}
    const controller=new AbortController();
    let mounted=true;
    setTracking(true);setTrackError('');
    streamEvents(`/api/agent/orders/${encodeURIComponent(order.id)}/stream`,{token,signal:controller.signal,onEvent:(event,data)=>{
      if(!mounted)return;
      if(event==='order')setOrder(data);
      if(event==='error')setTrackError(data.message||'Tracking unavailable.');
      if(event==='done'&&data.reconnect)setTrackError('Tracking paused. Reconnect to keep following.');
    }}).catch(e=>{if(mounted&&e.name!=='AbortError')setTrackError(e.message);})
      .finally(()=>{if(mounted)setTracking(false);});
    return()=>{mounted=false;controller.abort();};
  },[token,order?.id,trackNonce]);
  async function onTrack(orderId){
    try{
      setTrackError('');
      const data=await api(`/api/agent/orders/${encodeURIComponent(orderId)}`,{token});
      setOrder(data);setTrackNonce(x=>x+1);
    }catch(e){setTrackError(e.message);}
  }

  function newChat(){
    if(busyRef.current)return;
    setMessages([]);setConversationId(null);setPreview(null);setApprovalStage(null);setInput('');setMobile('chat');
  }
  const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition;
  function voice(){
    if(!Recognition||listening||busy)return;
    try{
      const recognition=new Recognition();micRef.current=recognition;
      recognition.lang='en-IN';recognition.interimResults=false;recognition.maxAlternatives=1;
      recognition.onstart=()=>setListening(true);
      recognition.onresult=event=>{setInput(old=>[old,event.results[0][0].transcript].filter(Boolean).join(' '));inputRef.current?.focus();};
      recognition.onerror=()=>setListening(false);recognition.onend=()=>setListening(false);
      recognition.start();
    }catch{setListening(false);}
  }
  function speak(text){if(window.speechSynthesis){window.speechSynthesis.cancel();const utterance=new SpeechSynthesisUtterance(text);utterance.lang='en-IN';window.speechSynthesis.speak(utterance);}}

  return <div className={`workspace mobile-${mobile}`}>
    <Sidebar {...{profile,allergens,health,newChat,logout,busy,mobile,setMobile}}/>
    <main className="chat-panel">
      <header className="chat-header">
        <div className="mobile-logo"><Logo compact/></div>
        <div className="chat-title"><h1>Genie chat</h1><span>Personalised by your food preferences</span></div>
        <div className="chat-meta"><span className="location">◈ {profile.city}</span><Health state={health}/></div>
        <button className="mobile-logout icon-button" title="Sign out" onClick={logout}>↗</button>
      </header>
      <div className="mobile-tabs">
        <button className={mobile==='chat'?'active':''} onClick={()=>setMobile('chat')}>Chat</button>
        <button className={mobile==='cart'?'active':''} onClick={()=>setMobile('cart')}>Cart & order ({cart?.total_quantity??0})</button>
        <button onClick={newChat} disabled={busy}>＋ New</button>
      </div>
      <div className="chat-scroll">
        {!messages.length?<Welcome profile={profile} onPrompt={send} disabled={busy}/>:<div className="conversation">{messages.map(message=><Message key={message.id} message={message} speak={speak}/>)}<div ref={bottom}/></div>}
        {preview&&<button className="mobile-checkout-link primary" onClick={()=>setMobile('cart')}>Review {approvalStage==='second'?'second ':' '}approval · {money(preview.total)} →</button>}
      </div>
      <div className="composer-wrap">
        <form className="composer" onSubmit={e=>{e.preventDefault();send(input);}}>
          <textarea ref={inputRef} value={input} onChange={e=>setInput(e.target.value)} maxLength={4000} placeholder="Tell Genie what you'd like to eat…" rows={2} aria-label="Message Genie" disabled={busy} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();send(input);}}}/>
          <div className="composer-actions"><div className="composer-left">{Recognition&&<button type="button" className={'mic '+(listening?'listening':'')} onClick={voice} disabled={busy||listening} title="Use browser voice input (may use online speech services)" aria-label="Voice input">{listening?'● Listening':'◉ Voice'}</button>}<span>Try “spicy under ₹300”</span></div><button type="submit" className="send" disabled={busy||!input.trim()} aria-label="Send message">{busy?<span className="spinner"/>:'↑'}</button></div>
        </form>
        <p className="composer-note">Genie checks catalogued ingredients. Cross-contamination cannot be guaranteed. Orders are simulated.</p>
      </div>
    </main>
    <CartPanel {...{cart,cartError,preview,approvalStage,busy,send,order,tracking,trackError,onTrack}} retry={()=>setTrackNonce(x=>x+1)} refresh={refreshCart}/>
    <div className="mobile-cart-header"><Logo compact/><strong>Cart & order</strong><button className="secondary" onClick={()=>setMobile('chat')}>← Chat</button></div>
  </div>;
}

function App(){
  const [token,setToken]=useState(()=>sessionStorage.getItem(tokenKey)||'');
  const [profile,setProfile]=useState(null);
  const [health,setHealth]=useState('checking');
  const [loading,setLoading]=useState(Boolean(token));
  const [startupError,setStartupError]=useState('');
  useEffect(()=>{
    let active=true;
    const check=()=>api('/health').then(()=>{if(active)setHealth('online');}).catch(()=>{if(active)setHealth('offline');});
    check();const timer=setInterval(check,30000);
    return()=>{active=false;clearInterval(timer);};
  },[]);
  useEffect(()=>{
    if(!token||profile)return;
    let active=true;
    api('/api/auth/me',{token}).then(p=>{if(active){setProfile(p);setLoading(false);}}).catch(e=>{
      if(active){setStartupError(e.message);sessionStorage.removeItem(tokenKey);setToken('');setLoading(false);}
    });
    return()=>{active=false;};
  },[token,profile]);
  function onLogin(newToken,newProfile){
    sessionStorage.setItem(tokenKey,newToken);setToken(newToken);setProfile(newProfile);setStartupError('');setLoading(false);
  }
  function logout(){
    sessionStorage.removeItem(tokenKey);setProfile(null);setToken('');window.speechSynthesis?.cancel();
  }
  if(loading)return <div className="loading-screen"><Logo/><span className="spinner"/><p>Opening your Genie session…</p></div>;
  if(!token||!profile)return <>{startupError&&<div className="startup-error" role="alert">{startupError}</div>}<AuthScreen onLogin={onLogin} health={health}/></>;
  return <Workspace key={profile.id} {...{token,profile,logout,health}}/>;
}

createRoot(document.getElementById('root')).render(<App/>);
