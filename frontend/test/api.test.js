import test from 'node:test';
import assert from 'node:assert/strict';
import { parseEvent, streamEvents, money, ApiError, signIn } from '../src/api.js';

test('SSE parses CRLF and ignores heartbeat comments', () => {
  assert.equal(parseEvent(': heartbeat'), null);
  assert.deepEqual(parseEvent('event: tool\r\ndata: {"tool_name":"view_cart","success":true}'), {
    event:'tool',data:{tool_name:'view_cart',success:true},
  });
});

test('SSE parses fragmented UTF-8 records in order', async () => {
  const oldFetch = globalThis.fetch;
  const bytes = new TextEncoder().encode('event: tool\r\ndata: {"tool_name":"search_restaurants"}\r\n\r\nevent: result\ndata: {"message":"Total ₹92"}\n\n');
  const chunks = [bytes.slice(0, 8), bytes.slice(8, 42), bytes.slice(42, 75), ...Array.from(bytes.slice(75), x => Uint8Array.of(x))];
  try {
    globalThis.fetch = async (_path, init) => {
      assert.equal(init.headers.get('Authorization'), 'Bearer test-token');
      return new Response(new ReadableStream({start(c){for(const chunk of chunks)c.enqueue(chunk);c.close();}}), {
        headers:{'Content-Type':'text/event-stream'},
      });
    };
    const events=[];
    await streamEvents('/api/agent/chat/stream', {token:'test-token',method:'POST',body:{message:'test'},onEvent:(event,data)=>events.push([event,data])});
    assert.equal(events.length,2);
    assert.equal(events[0][0],'tool');
    assert.equal(events[1][1].message,'Total ₹92');
  } finally { globalThis.fetch=oldFetch; }
});

test('HTTP authentication errors are surfaced instead of treated as results',async()=>{
  const oldFetch = globalThis.fetch;
  try {
    globalThis.fetch=async()=>Response.json({detail:'Invalid token'},{status:401});
    await assert.rejects(streamEvents('/api/agent/chat/stream',{token:'bad',onEvent:()=>{}}),
      error=>error instanceof ApiError&&error.status===401&&error.message==='Invalid token');
  } finally {globalThis.fetch=oldFetch;}
});

test('demo auth sends only the required profile',async()=>{
  const oldFetch=globalThis.fetch;
  try {
    globalThis.fetch=async(path,init)=>{
      assert.equal(path,'/api/eval/token');
      assert.deepEqual(JSON.parse(init.body),{city:'Bengaluru',diet:'veg',allergens:['peanut'],budget:500});
      return Response.json({token:'fresh-token'});
    };
    assert.equal(await signIn({city:'Bengaluru',diet:'veg',allergens:['peanut'],budget:'500',name:'unused'},'demo'),'fresh-token');
  } finally{globalThis.fetch=oldFetch;}
});

test('currency is formatted using Indian rupees',()=>{
  assert.equal(money('2100'),'₹2,100');
  assert.equal(money('92.50'),'₹92.5');
  assert.equal(money(undefined),'₹0');
});
