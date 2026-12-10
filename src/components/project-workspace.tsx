import { useState } from 'react';
import { ArrowRight, Check, ChevronDown, Folder, Layers, Plus, X } from 'lucide-react';
import { epicProgress, epicStage, moveStory, stages, storyProgress, storyStage, type ComposerProject, type ProjectTask, type Stage } from '../lib/projects';
import { TaskEditor } from './task-editor';
import type { Story } from '../lib/workflow';

type Props = { projects: ComposerProject[]; projectId: string; taskId: string; view: string; query: string; onProjects: (projects: ComposerProject[]) => void; onSelect: (projectId: string, taskId?: string, view?: string) => void; onView: (view: string) => void; onQuery: (query: string) => void; onOpen: (task: ProjectTask) => void; onClose: () => void };
function Progress({ value, label }: { value: number; label: string }) {
  return <div className="item-progress"><div><span>ВЫПОЛНЕНИЕ</span><b>{value}%</b></div><div className="progress-track" role="progressbar" aria-label={label} aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${value}%` }}/></div></div>;
}
export function ProjectWorkspace(props: Props) {
  const { projects, projectId, taskId, view, query, onProjects, onSelect, onView, onQuery, onOpen, onClose } = props;
  const project = projects.find(p => p.id === projectId) ?? projects[0]!;
  const task = project.tasks.find(t => t.id === taskId);
  const [form, setForm] = useState(''); const [name, setName] = useState(''); const [path, setPath] = useState('');
  const [description, setDescription] = useState('');
  const [dragged, setDragged] = useState(''); const [feedback, setFeedback] = useState('');
  const updateTask = (fn: (t: ProjectTask) => ProjectTask) => onProjects(projects.map(p => p.id === project.id ? { ...p, tasks: p.tasks.map(t => t.id === task?.id ? fn(t) : t) } : p));
  const startForm = (value: string) => { setForm(value); setDescription(''); setName(''); setPath(''); };
  const submit = () => {
    const title = name.trim(); if (!title) return;
    if (form === 'project') { const id = `project-${Date.now()}`; onProjects([...projects, { id, name: title, path: path.trim(), tasks: [] }]); onSelect(id); setFeedback(`Проект «${title}» добавлен в сессию.`); }
    if (form === 'task') { const id = `TSK-${String(Math.max(0, ...project.tasks.map(t => Number(t.id.replace('TSK-', '')) || 0)) + 1).padStart(3, '0')}`; onProjects(projects.map(p => p.id === project.id ? { ...p, tasks: [...p.tasks, { id, title, description: description.trim(), epics: [], stories: [] }] } : p)); onSelect(project.id, id); }
    setForm('');
  };
  const move = (id: string, stage: Stage) => { updateTask(t => ({ ...t, stories: t.stories.map(s => s.id === id ? moveStory(s, stage) : s) })); setFeedback(`${id} → ${stage}. Прогресс Epic обновлён.`); setDragged(''); };
  const storyCard = (story: Story) => (
    <article className="kanban-card" key={story.id} aria-label={`Story ${story.id}`}
      onClick={() => onView(story.id)} draggable
      onDragStart={e => { e.dataTransfer.setData('text/plain', story.id); setDragged(story.id); }}
      onDragEnd={() => setDragged('')}>
      <div className="card-meta"><span>{story.id}</span><span className="dim">{story.epicId}</span></div>
      <h3><button>{story.title}</button></h3>
      <Progress value={storyProgress(story)} label={`Прогресс ${story.id}`}/>
    </article>
  );
  const epicCard = (id: string, title: string) => {
    const children = task?.stories.filter(s => s.epicId === id) ?? [];
    return <article className="kanban-card epic-card" key={id} onClick={() => onView(id)} aria-label={`Epic ${id}`}>
      <div className="card-meta"><span><Layers size={12}/> {id}</span></div>
      <h3><button>{title}</button></h3>
      <Progress value={epicProgress(children)} label={`Прогресс ${id}`}/>
    </article>;
  };
  const totalStories = project.tasks.reduce((sum, t) => sum + t.stories.length, 0);
  const filteredTasks = project.tasks.filter(t => `${t.id} ${t.title}`.toLowerCase().includes(query.toLowerCase()));
  return <div className="project-workspace" role="dialog" aria-modal="true" aria-label="Обзор проекта">
    <header className="project-workspace-header"><div className="workspace-wordmark">WORKFLOW<span> / PROJECTS</span></div><span className="demo-chip">DEMO · СЕССИЯ</span><button className="icon-button" aria-label="Закрыть обзор" onClick={onClose}><X size={20}/></button></header>
    <div className="project-switch-row"><div><Folder size={16}/><select aria-label="Выбрать проект" value={project.id} onChange={e => { onSelect(e.target.value); onQuery(''); setForm(''); }}>{projects.map(p => <option value={p.id} key={p.id}>{p.name}</option>)}</select><ChevronDown size={13}/></div><span className="dim">{project.path || 'Папка не указана'}</span><button className="button" onClick={() => startForm('project')}><Plus size={14}/> Новый проект</button></div>
    <section className="project-intro"><div><div className="eyebrow">WORKSPACE / {String(projects.indexOf(project) + 1).padStart(2, '0')}</div><h1>{project.name}<span>_</span></h1><p>От замысла до слияния. Все задачи, Epics и Stories — в одном месте.</p></div><div className="project-stat"><strong>{String(project.tasks.length).padStart(2, '0')}</strong><span>ЗАДАЧИ</span></div><div className="project-stat"><strong>{String(totalStories).padStart(2, '0')}</strong><span>Story</span></div><div className="project-stat"><strong>{epicProgress(project.tasks.flatMap(t => t.stories))}<small>%</small></strong><span>ВЫПОЛНЕНО</span></div></section>
    <div className="project-layout"><aside className="project-tasks"><div className="project-section-title"><h2>01 / ЗАДАЧИ</h2><button aria-label="Новая задача" onClick={() => startForm('task')}><Plus size={16}/></button></div><input aria-label="Поиск задач" placeholder="Найти задачу…" value={query} onChange={e => onQuery(e.target.value)}/>{filteredTasks.map(t => <button key={t.id} className={`project-task-card ${task?.id === t.id ? 'is-selected' : ''}`} onClick={() => onSelect(project.id, t.id)}><div><span>{t.id}</span><span className={epicProgress(t.stories) === 100 ? 'success' : 'dim'}>{epicProgress(t.stories) === 100 ? '✓ DONE' : `${t.epics.length} ${t.epics.length === 1 ? 'Epic' : 'Epics'}`}</span></div><strong>{t.title}</strong><Progress value={epicProgress(t.stories)} label={`Прогресс задачи ${t.id}`}/><small>{t.stories.length} Story <ArrowRight size={12}/></small></button>)}{!filteredTasks.length && <div className="workspace-empty"><p>{query ? 'Задачи не найдены.' : 'Пока нет задач.'}</p>{!query && <button className="button" onClick={() => startForm('task')}>Создать первую задачу</button>}</div>}<button className="add-task-button" onClick={() => startForm('task')}><Plus size={14}/> Добавить задачу</button></aside>
    <section className="project-detail">{task ? <><div className="detail-heading"><div><div className="eyebrow">{task.id} / TASK BREAKDOWN</div><h2>{task.title}</h2><p>{task.description}</p></div><button className="button primary-button" disabled={!task.stories.length} onClick={() => onOpen(task)}>Открыть пульт <ArrowRight size={14}/></button></div><div className="board-options"><button className="button" onClick={() => onView('task')}>Детали задачи</button></div><div className="kanban-grid">{stages.map((stage, index) => {
      const stageStories = task.stories.filter(s => storyStage(s) === stage); const stageEpics = task.epics.filter(epic => epicStage(task.stories.filter(s => s.epicId === epic.id)) === stage);
      return <section key={stage} className={`kanban-column ${dragged ? 'drop-ready' : ''}`} aria-label={`Колонка ${stage}`} onDragOver={e => { if (dragged) e.preventDefault(); }} onDrop={e => { e.preventDefault(); const id = e.dataTransfer.getData('text/plain'); if (dragged === id && task.stories.some(s => s.id === id)) move(id, stage); }}><header><span><i className={`stage-dot stage-${index}`}/>{stage}</span><b>{stageEpics.length + stageStories.length}</b></header><div className="kanban-column-body">{stageEpics.map(epic => epicCard(epic.id, epic.title))}{stageStories.map(s => storyCard(s))}{!stageEpics.length && !stageStories.length && <div className="column-empty">{dragged ? 'Отпустите здесь' : '—'}</div>}</div></section>;
    })}</div>{(view === 'task' || task.epics.some(e => e.id === view) || task.stories.some(s => s.id === view)) && <TaskEditor key={project.id + task.id + view} itemId={view === 'task' ? undefined : view} task={task} update={updateTask} close={() => onView('kanban')}/>}
    </> : <div className="workspace-empty large-empty"><Folder size={32}/><h2>Начните с задачи</h2><p>Выберите задачу слева или создайте новую для этого проекта.</p><button className="button primary-button" onClick={() => startForm('task')}><Plus size={14}/> Новая задача</button></div>}</section></div>
    <footer className="project-workspace-footer"><span><Check size={12}/> {feedback || 'Прогресс Epics рассчитывается по вложенным Story'}</span><span>DEMO / Изменения до перезагрузки · Git и агент не подключены</span></footer>
    {form && <div className="workspace-form-backdrop"><form className="workspace-create-form" onSubmit={e => { e.preventDefault(); submit(); }}><div className="modal-heading"><h2>{form === 'project' ? 'Новый проект' : 'Новая задача'}</h2><button type="button" aria-label="Закрыть создание" onClick={() => setForm('')}><X size={18}/></button></div><label>Название<input aria-label="Название" autoFocus required value={name} onChange={e => setName(e.target.value)}/></label>{form === 'task' && <label>Описание<textarea rows={5} value={description} onChange={e => setDescription(e.target.value)}/></label>}{form === 'project' && <label>Папка проекта (необязательно)<input aria-label="Папка нового проекта" placeholder="~/projects/my-project" value={path} onChange={e => setPath(e.target.value)}/></label>}<p className="demo-caption">Демонстрация: изменения доступны только в этой сессии.</p><button className="button primary-button" type="submit" disabled={!name.trim()}><Plus size={14}/> Создать</button></form></div>}
  </div>;
}
