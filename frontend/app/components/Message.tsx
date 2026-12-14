/** A message for the user above the page (an error, or why there is no answer). */
export default function Message({ text }: { text: string }) {
  return (
    <p className="message" role="alert">
      {text}
    </p>
  );
}
