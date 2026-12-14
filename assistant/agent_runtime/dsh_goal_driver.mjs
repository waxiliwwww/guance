import { randomUUID } from 'node:crypto';
import { existsSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { performance } from 'node:perf_hooks';

export const name = 'guance-dsh-goal';
export const inject = ['headlessStartup', 'goals', 'agents', 'sessions', 'agentDefaultModel'];
const emit = event => process.stdout.write(JSON.stringify(event) + '\n');
const ref = goal => ({id: goal.id, revision: goal.revision});
function attemptUsage(data) {
  return data.usage || [...(data.stream || [])].reverse().find(frame => frame.type === 'usage')?.usage;
}

async function run(ctx, options) {
  await ctx.get('loader')?.await();
  const { installModelSelection } = await import(pathToFileURL(options.agentModule).href);
  const { sessionId } = ctx.get('headlessStartup');
  const { agents, goals, sessions, agentDefaultModel } = ctx;
  const selection = agentDefaultModel.currentSelection();
  const fs = ctx.get('fs');
  const cwd = fs ? fs.processPath(await fs.resolve('.')) : process.cwd();
  const args = {
    agentOptions: {provider: selection.provider, model: selection.model},
    setup: scope => { installModelSelection(scope, {current: selection, assembled: undefined}); }
  };
  if (sessionId) {
    const observation = await ctx.get('sessionQuery').observeSession(sessionId);
    try {
      if (observation.header.cwd !== cwd || observation.header.parentSession || observation.header.origin === 'subagent')
        throw new Error('Cannot adopt the requested Goal session in this workspace');
    } finally { observation[Symbol.dispose](); }
    if (agents.get(sessionId)) throw new Error('Goal session already has a live driver');
  }
  const id = sessionId || 'session-' + randomUUID();
  const {agent} = sessionId
    ? await agents.resume({...args,resumeSessionId: id})
    : await agents.create({...args,sessionId: id,meta:{cwd}});
  emit({type:'session',sessionId:id});
  await agent.whenIdle();
  const start=performance.now();
  let spent=0,turns=0,meterKnown=true,final='',reason=null,halt=null,ended=false;
  const elapsed=()=>Math.max(0,(performance.now()-start)/1000);
  const meter=()=>({turns,elapsed_seconds:elapsed(),usage_units:meterKnown ? spent : null,
    unit:'uncached_input_plus_output_tokens_not_currency'});
  const view=()=>goals.get(agent);
  const stop=code=>{
    if(halt)return;
    halt=code;
    const current=view();
    if(current?.phase==='active'){
      if(code==='owner-stop')goals.pause(agent,ref(current));
      else goals.block(agent,ref(current),{code,message:'Guance goal boundary: '+code});
    }
  };
  const budget=options.remaining;
  const unlisten=ctx.on('session/event',(session,event)=>{
    if(session!==agent.session || ended)return;
    const data=event.data;
    if(event.type==='turn/start'){turns++;emit({type:'goal_round',round:turns});return;}
    if(event.type==='assistant/message' || event.type==='assistant/attempt'){
      const usage=attemptUsage(data);
      if(!Number.isSafeInteger(usage?.inputTokens)||!Number.isSafeInteger(usage?.outputTokens))meterKnown=false;
      else spent+=usage.inputTokens+usage.outputTokens;
      if(event.type==='assistant/message'){
        const text=data.message.content.filter(block=>block.type==='text').map(block=>block.text).join('');
        if(text)final=text;
      }
      if(!meterKnown)stop('usage-unknown');
      else if(spent>=budget.max_usage_units)stop('usage-limit');
      return;
    }
    if(event.type==='turn/end'){
      reason=data.reason?.kind;
      if(reason!=='completed')stop('turn-'+(reason||'unknown'));
    }
  });
  let timer;
  try {
    const current=view();
    if(current && current.phase!=='complete'){
      if(options.nativeGoalId && current.id!==options.nativeGoalId)throw new Error('Native Goal identity differs from ledger');
      if(!options.nativeGoalId)throw new Error('Unlinked native Goal; refusing to replace it');
      const edited=goals.edit(agent,ref(current),{
        objective:options.objective,maxGoalRounds:current.roundsStarted+budget.max_turns
      });
      goals.resume(agent,ref(edited));
    } else {
      if(options.nativeGoalId)throw new Error('Previously linked DSH Goal is already complete or missing');
      goals.create(agent,{objective:options.objective,maxGoalRounds:budget.max_turns});
    }
    await sessions.flush(agent.session);
    emit({type:'goal_view',goal:view()});
    timer=setInterval(()=>{
      try{
        if(existsSync(options.stopPath)){stop('owner-stop');if(agent.status==='running')agent.cancel({kind:'parent'});}
        else if(elapsed()>=budget.max_seconds){stop('time-limit');if(agent.status==='running')agent.cancel({kind:'parent'});}
      }catch(error){emit({type:'error',message:String(error)});}
    },100);
    // DSH schedules another native round asynchronously after its idle/checkpoint edge.
    // Continue owning the process until the persisted Goal is terminal.
    while(true){
      await new Promise(resolve=>setTimeout(resolve,80));
      const current=view();
      if(agent.status==='idle'&&(current?.phase!=='active'||current.activation!=='armed'||halt))break;
    }
    ended=true;
    await sessions.flush(agent.session);
    const last=view();
    emit({type:'goal_result',goal:last,text:final,halt,reason,usage:meter()});
    ctx.get('appExit')(0);
  } finally {
    clearInterval(timer);
    unlisten();
  }
}
export function apply(ctx, options){
  run(ctx,options).catch(error=>{
    emit({type:'error',message:error instanceof Error ? error.message : String(error)});
    ctx.get('appExit')(1);
  });
}
