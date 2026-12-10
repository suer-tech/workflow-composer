import { useEffect, useRef, useState } from 'react';
import { Check, ChevronRight, Layers, Pencil, Plus, Trash2, X } from 'lucide-react';
import type { Epic, ProjectTask } from '../lib/projects';

type Props = {
  task: ProjectTask;
  itemId: string | undefined;
  update: (change: (task: ProjectTask) => ProjectTask) => void;
  close: () => void;
};

function nextId(prefix: string, items: { id: string }[]) {
  const max = Math.max(0, ...items.map(item => Number(item.id.split('-')[1]) || 0));
  return prefix + '-' + String(max + 1).padStart(2, '0');
}

function Fields({ item, change }: { item: Epic; change: (patch: Partial<Pick<Epic, 'title' | 'description'>>) => void }) {
  return <div className="task-fields">
    <label>Название<input autoFocus value={item.title} onChange={e => change({ title: e.target.value })}/></label>
    <label>Описание<textarea rows={4} value={item.description ?? ''} onChange={e => change({ description: e.target.value })}/></label>
  </div>;
}

export function TaskEditor({ task, itemId, update, close }: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  const story = task.stories.find(s => s.id === itemId);
  const epic = task.epics.find(e => e.id === itemId);
  const current = story ?? epic ?? task;
  const [confirmation, setConfirmation] = useState<{ message: string; remove: () => void } | null>(null);
  const confirmDialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (confirmation) confirmDialog.current?.showModal();
  }, [confirmation]);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);
  function addEpic() {
    const id = nextId('EPIC', task.epics);
    setEditing(id);
    update(t => ({ ...t, epics: [...t.epics, { id, title: 'Новый Epic', description: '' }] }));
  }
  function addStory(epicId: string) {
    const id = nextId('STR', task.stories);
    setEditing(id);
    update(t => {
      return { ...t, stories: [...t.stories, { id, epicId, title: 'Новая Story', description: '', branch: 'feat/' + id.toLowerCase(), phase: 'BACKLOG', status: 'PENDING', tone: 'dim', added: 0, removed: 0 }] };
    });
  }
  function editButton(id: string) {
    const active = editing === id;
    const label = active ? 'Завершить редактирование ' + id : 'Редактировать ' + id;
    return <button className="icon-button" aria-label={label} title={label} onClick={() => setEditing(active ? null : id)}>
      {active ? <Check size={15}/> : <Pencil size={14}/>}
    </button>;
  }
  return <dialog ref={dialog} className="task-editor" aria-labelledby="editor-title"
    onKeyDown={e => e.stopPropagation()} onCancel={e => { e.preventDefault(); close(); }}>
    <header><div><small>{story ? 'Story · ' : epic ? 'Epic · ' : ''}{current.id}</small><h2 id="editor-title">{current.title}</h2></div>
      <button className="icon-button" aria-label="Закрыть детали" onClick={close}><X size={18}/></button></header>
    <div className="editor-body">
      {story && <section aria-label={'Story ' + story.id}>
        <div className="editor-actions">{editButton(story.id)}
          {editing === story.id && <button className="icon-button" aria-label={'Удалить ' + story.id} onClick={() => {
            setConfirmation({ message: 'Удалить Story «' + story.title + '»?', remove: () => {
              update(t => ({ ...t, stories: t.stories.filter(s => s.id !== story.id) }));
              close();
            } });
          }}><Trash2 size={14}/></button>}
        </div>
        {editing === story.id
          ? <Fields item={story} change={patch => update(t => ({ ...t, stories: t.stories.map(s => s.id === story.id ? { ...s, ...patch } : s) }))}/>
          : <p className="editor-description">{story.description || 'Описание не добавлено.'}</p>}
      </section>}
      {task.epics.filter(e => !itemId || e.id === itemId).map(epic => <section className="editor-epic" key={epic.id} aria-label={'Epic ' + epic.id}>
        <header><h3><Layers size={15}/>{epic.title || 'Без названия'}</h3>
          <div className="editor-actions">{editButton(epic.id)}
            {editing === epic.id && <button className="icon-button" aria-label={'Удалить ' + epic.id} onClick={() => {
              setConfirmation({ message: 'Удалить Epic «' + epic.title + '» и все его Story?', remove: () => {
                update(t => ({ ...t, epics: t.epics.filter(e => e.id !== epic.id), stories: t.stories.filter(s => s.epicId !== epic.id) }));
                if (itemId) close();
                else setEditing(null);
              } });
            }}><Trash2 size={14}/></button>}
          </div></header>
        {editing === epic.id
          ? <Fields item={epic} change={patch => update(t => ({ ...t, epics: t.epics.map(e => e.id === epic.id ? { ...e, ...patch } : e) }))}/>
          : <p className="editor-description">{epic.description || 'Описание не добавлено.'}</p>}
        <ul className="editor-stories">{task.stories.filter(s => s.epicId === epic.id).map(story =>
          <li key={story.id}>
            <div className="editor-story-row">
              {editing === story.id ? <strong>{story.title || 'Без названия'}</strong> :
                <details><summary><ChevronRight size={14}/>{story.title || 'Без названия'}</summary>
                  <p className="editor-description">{story.description || 'Описание не добавлено.'}</p>
                </details>}
              <div className="editor-actions">{editButton(story.id)}
                {(editing === epic.id || editing === story.id) && <button className="icon-button" aria-label={'Удалить ' + story.id} onClick={() => {
                  setConfirmation({ message: 'Удалить Story «' + story.title + '»?', remove: () => {
                    update(t => ({ ...t, stories: t.stories.filter(s => s.id !== story.id) }));
                    if (editing === story.id) setEditing(null);
                  } });
                }}><Trash2 size={14}/></button>}
              </div>
            </div>
            {editing === story.id && <Fields item={story} change={patch => update(t => ({ ...t, stories: t.stories.map(s => s.id === story.id ? { ...s, ...patch } : s) }))}/>}
          </li>)}</ul>
        {editing === epic.id && <button className="button" onClick={() => addStory(epic.id)}><Plus size={14}/> Добавить Story</button>}
      </section>)}
    </div>
    {!itemId && <footer><button className="button primary-button" onClick={addEpic}><Plus size={14}/> Добавить Epic</button></footer>}
    {confirmation && <dialog ref={confirmDialog} className="delete-confirmation" aria-labelledby="delete-question"
      onCancel={e => { e.preventDefault(); e.stopPropagation(); setConfirmation(null); }}>
      <h3 id="delete-question">{confirmation.message}</h3>
      <div className="editor-actions">
        <button className="button" autoFocus onClick={() => setConfirmation(null)}>Отмена</button>
        <button className="button" onClick={() => { confirmation.remove(); setConfirmation(null); }}>Удалить</button>
      </div>
    </dialog>}
  </dialog>;
}
