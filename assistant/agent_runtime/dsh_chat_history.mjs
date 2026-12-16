// Keep the native append-only log. Only shorten stale read results on the model surface.
export const name = 'guance-chat-history';
export const inject = ['tokenMeter'];

export function prune(session, meter) {
  const nodes = [...session.surface.nodes];
  const tools = new Map();
  let lastUser = -1;
  for (let i=0; i<nodes.length; i++) {
    const event = session.eventAt(nodes[i]);
    const message = event.data.message ?? event.data;
    if (event.type === 'user/message' && message.source?.kind === 'user') lastUser = i;
    if (event.type === 'assistant/message') {
      for (const block of message.content ?? []) {
        if (block.type === 'tool-call' && block.name.startsWith('mcp__guance__get_'))
          tools.set(block.id, block.name);
      }
    }
  }
  let count = 0;
  for (let i=0; i<lastUser; i++) {
    const seq = nodes[i], event = session.eventAt(seq);
    if (event.type !== 'tool/result') continue;
    const original = session.deriveEventMessage(event);
    const tool = tools.get(original.toolCallId);
    if (!tool || original.isError || original.content.some(b => b.type !== 'text')) continue;
    const text = original.content.map(b => b.text).join(' ');
    if (text.length <= 1200) continue;
    const preview = Array.from(text).slice(0,220).join('');
    const message = {...original,content:[{type:'text',text:
      '[历史查询摘录，当前状态请重新查询] ' + tool + ' ' + preview + '…'}]};
    session.append('compaction/prune', {
      shadowedRange:{start:seq,end:seq}, shadowedSeqs:[seq],
      shadowedTokenCount:meter.estimateMessage(original)
    });
    session.append('tool/result',{...event.data,message},{
      surfaceOp:{op:'replace',startSeq:seq,endSeq:seq}, sourceEventSeqs:[seq]
    });
    count++;
  }
  return count;
}

export function apply(ctx, options) {
  let done = false;
  ctx.on('agent/pre-step', ({agent,signal}, next) => {
    if (!done && !signal.aborted && agent.session.id === options.sessionId) {
      done = true;
      try { prune(agent.session,ctx.tokenMeter); }
      catch (error) { ctx.logger.warn('History reduction skipped: ' + error.name); }
    }
    return next();
  });
}
