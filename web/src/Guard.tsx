import { Component, type ReactNode } from "react";
import { tellFault } from "./faults";

// Сбой рисования (T62, круг 109). 1 неполная запись в ответе сервера роняла не строку, а всю CRM:
// React без охраны снимает дерево целиком, и человек видел белую страницу без меню. Охрана держит
// сбой в своём месте: раздел, окно или, если упал каркас, вся страница.
// fallen — что показать вместо упавшего. cause — текст ошибки для того, кто будет её искать.
// place — где упало: о сбое узнаёт и владелец платформы (T92). Функция: место называет миг сбоя.
type Props = {
  place: () => string;
  fallen: (cause: string, again: () => void) => ReactNode;
  children: ReactNode;
};
type State = { cause: string | null; lost?: unknown };

export class Guard extends Component<Props, State> {
  state: State = { cause: null };
  down = false;

  static getDerivedStateFromError(problem: unknown) {
    return { cause: problem instanceof Error ? problem.message : String(problem) };
  }

  // Упала сама замена: рисовать её снова — круг без конца. Сбой уходит охране выше.
  componentDidCatch(problem: unknown) {
    tellFault(this.props.place(), problem);
    if (this.down) this.setState({ lost: problem });
    this.down = true;
  }

  again = () => {
    this.down = false;
    this.setState({ cause: null });
  };

  render() {
    const { cause, lost } = this.state;
    if (lost !== undefined) throw lost;
    return cause === null ? this.props.children : this.props.fallen(cause, this.again);
  }
}
