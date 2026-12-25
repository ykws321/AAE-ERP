import { formatPhone } from "../format";
import OutLink from "./OutLink";

// Номер — ссылка: с телефона по нажатию звонят, а не переписывают цифры (T62). Неполный номер
// и адрес почты остаются текстом: по ним не позвонить.
export default function PhoneLink({ phone }: { phone: string }) {
  if (!/^\+\d{8,15}$/.test(phone)) return <span className="num">{phone}</span>;
  return (
    <OutLink href={`tel:${phone}`} look="phone-link num">
      {formatPhone(phone)}
    </OutLink>
  );
}
