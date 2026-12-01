import { createContext } from "react";

// Просьба открыть диалог в разделе «Сообщения». Её ставит карточка клиента или сделки.
export const OpenDialog = createContext<(dialogId: number) => void>(() => {});
