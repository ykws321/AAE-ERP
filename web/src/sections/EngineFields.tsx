import { t } from "../strings";

// Поля модели ИИ и уровня усилия (S72): настройка агента в консоли и карточка запуска.
// Модель — поле с подсказкой из списка: имя новой модели тоже можно вписать.

export function ModelField(props: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}) {
  return (
    <label className="field">
      {t.agent.model}
      <input
        type="text"
        list={props.id}
        autoComplete="off"
        maxLength={60}
        placeholder={props.placeholder}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
      />
      <datalist id={props.id}>
        {t.agent.models.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
    </label>
  );
}

export function EffortField(props: {
  value: string;
  onChange: (value: string) => void;
  // Карточка запуска: пустое значение — «как в настройке агента».
  inherit?: string;
}) {
  return (
    <label className="field">
      {t.agent.effort}
      <select value={props.value} onChange={(event) => props.onChange(event.target.value)}>
        {Object.entries(t.agent.efforts).map(([code, label]) => (
          <option key={code || "default"} value={code}>
            {code === "" && props.inherit ? props.inherit : label}
          </option>
        ))}
      </select>
    </label>
  );
}
