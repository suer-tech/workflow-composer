// Reading journal entries uses the same permission as reading artifacts.
export const storyTools={
  project_journal:"История проблем проекта, решений и результатов исправлений",
  story_overview:"История попыток и замечаний по фазам задачи и текущей Story",
  story_search:"Поиск по истории попыток, артефактам и заметкам",
  story_read:"Чтение выбранной записи или версии артефакта",
  story_note:"Сохранить подход, результат проверки и основание решения"
};
export const storyReadRequiresArtifact=name=>Object.hasOwn(storyTools,name) && name!=="story_note";
