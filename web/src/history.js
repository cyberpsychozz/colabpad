// A history entry is one gesture, even when the saved ink crosses chunk borders.
export function createStrokeHistory(apply) {
  const past = [], future = [];
  return {
    get canUndo() { return past.length > 0; },
    get canRedo() { return future.length > 0; },
    remember(action) {
      past.push(action);
      future.length = 0;
    },
    undo() {
      const action = past.pop();
      if (!action) return;
      future.push(action);
      apply({ ...action, hidden: !action.hidden });
    },
    redo() {
      const action = future.pop();
      if (!action) return;
      past.push(action);
      apply(action);
    },
  };
}
