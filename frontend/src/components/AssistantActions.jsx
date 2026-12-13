import { actionHref, openAssistantAction } from '../assistantActions.js';

export default function AssistantActions({ actions = [], audience = 'citizen', onOpen }) {
  return <div className="assistant-actions">{actions.slice(0, 3).map((action) => {
    const href = actionHref(action, audience);
    return href ? <a key={action.id} href={href} onClick={(event) => {
      if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      openAssistantAction(action, audience, onOpen);
    }}>{action.label}<span aria-hidden="true"> →</span></a> : null;
  })}</div>;
}
