export function parseTopics(raw) {
  const topics = JSON.parse(raw);
  if (!Array.isArray(topics) || !topics.length || !topics.every(topic =>
    Array.isArray(topic?.messages) && topic.messages.every(message =>
      ['assistant', 'user'].includes(message?.role) && typeof message.text === 'string')
  )) throw new TypeError('Invalid Gemini history');
  return historyTopics(topics);
}

// Keep drafts and empty topics in memory only, including when reading older saves.
export function historyTopics(topics) {
  return topics.filter(topic => topic.messages.length).map(({messages}) => ({messages}));
}

// The adapter receives a snapshot of this topic only. Racing the timer also covers
// bridges that ignore AbortSignal or never settle after a network disconnect.
export async function requestReply(adapter, messages, controller, timeout = 30000) {
  const {signal} = controller;
  const timer = setTimeout(() => controller.abort('timeout'), timeout);
  try {
    const text = await Promise.race([
      adapter({messages: messages.slice(), signal}),
      new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason), {once: true})),
    ]);
    if (typeof text !== 'string' || !text.trim()) throw new Error('Empty Gemini reply');
    return text;
  } finally {
    clearTimeout(timer);
  }
}
