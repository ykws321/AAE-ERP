import { formatPhone } from "../format";

// Номер — ссылка: с телефона по нажатию звонят, а не переписывают цифры (T62). Неполный номер
// и адрес почты остаются текстом: по ним не позвонить.
export default function PhoneLink({ phone }: { phone: string }) {
  if (!/^\+\d{8,15}$/.test(phone)) return <span className="num">{phone}</span>;
  return (
    <a className="link phone-link num" href={`tel:${phone}`}>
      {formatPhone(phone)}
    </a>
  );
}
