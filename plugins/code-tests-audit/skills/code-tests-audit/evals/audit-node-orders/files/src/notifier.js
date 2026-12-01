// Sends e-mails through an external provider.
export async function sendEmail(to, subject, body) {
  const res = await fetch('https://api.mail-provider.example/send', {
    method: 'POST',
    body: JSON.stringify({ to, subject, body }),
  });
  if (!res.ok) throw new Error('mail failed');
}
