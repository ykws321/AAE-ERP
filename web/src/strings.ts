// Все тексты экрана лежат в этом файле. Компонент не содержит текст на русском языке.

export const t = {
  company: "AlmatyAgroExport",
  product: "CRM",
  navLabel: "Разделы",
  loading: "Загрузка…",
  loadError: "Система не отвечает. Проверьте связь и обновите страницу.",
  login: {
    title: "Вход в систему",
    email: "Почта",
    password: "Пароль",
    submit: "Войти",
    wait: "Вход…",
  },
  logout: "Выйти",
  sectionInWork: "Раздел в разработке.",
  noSections: "Для этой роли пока нет разделов.",
  errors: {
    invalid_credentials: "Неверная почта или пароль.",
    too_many_attempts: "Слишком много неверных попыток. Повторите вход через 15 минут.",
    role_cannot_login: "Эта учётная запись не входит через экран входа.",
    bad_request: "Заполните почту и пароль.",
    unauthorized: "Сеанс закончился. Войдите снова.",
    forbidden: "У вашей роли нет доступа к этому разделу.",
    server_error: "Система не отвечает. Повторите попытку позже.",
  } as Record<string, string>,
  roles: {
    manager: "Менеджер",
    team_lead: "Руководитель группы",
    sales_head: "РОП",
    director: "Директор",
    marketer: "Маркетолог",
    technologist: "Технолог",
    accountant: "Бухгалтер",
    storekeeper: "Кладовщик",
    catalog_keeper: "Ответственный за справочник",
    platform_owner: "Владелец платформы",
    agent: "Агент",
  } as Record<string, string>,
  menu: {
    my_day: "Мой день",
    clients: "Клиенты",
    orders: "Заказы",
    chat: "Общение",
    products: "Товары",
    campaigns: "Кампании",
    reports: "Отчёты",
    stock: "Склад",
    documents: "Документы",
    catalog_queue: "Очередь справочника",
    console: "Консоль платформы",
    audit: "Журнал действий",
    access: "Доступы",
  } as Record<string, string>,
};

export function errorText(code: string): string {
  return t.errors[code] ?? t.errors.server_error;
}
