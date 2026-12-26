// Sends the sign-in mail through the deployment's relay, and never sends the relay's login unencrypted.
import nodemailer from "nodemailer";
import { smtpSettings } from "@/lib/smtp-settings";

interface SendEmailOptions {
  to: string;
  subject: string;
  html: string;
  text?: string;
}

/**
 * Send an email through the relay of the SMTP_* settings.
 */
export async function sendEmail({ to, subject, html, text }: SendEmailOptions): Promise<void> {
  const smtp = smtpSettings();
  if (smtp.state === "off") throw new Error("SMTP_HOST is not set. No mail is sent.");
  if (smtp.state === "faulty") throw new Error(smtp.reason);

  const transporter = nodemailer.createTransport({
    host: smtp.host,
    port: smtp.port,
    secure: smtp.secure,
    // A login never travels unencrypted: a relay that offers no STARTTLS is refused before it is sent.
    // Without a login nodemailer still takes STARTTLS when the relay offers it.
    requireTLS: !!smtp.login,
    auth: smtp.login,
  });

  await transporter.sendMail({
    from: smtp.from,
    to,
    subject,
    html,
    text: text || html.replace(/<[^>]*>/g, ""),
  });
}

/**
 * Send magic link email for authentication
 */
export async function sendMagicLinkEmail(email: string, magicLink: string): Promise<void> {
  const appName = "Vexa";

  const html = `
    <!DOCTYPE html>
    <html>
      <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Sign in to ${appName}</title>
      </head>
      <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif; background-color: #fff; margin: 0; padding: 0;">
        <table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color: #fff;">
          <tr>
            <td align="center" style="padding: 40px 20px;">
              <table width="100%" border="0" cellspacing="0" cellpadding="0" style="max-width: 480px;">
                <!-- Logo -->
                <tr>
                  <td style="padding-bottom: 32px;">
                    <span style="font-size: 24px; font-weight: 700; color: #000;">${appName}</span>
                  </td>
                </tr>

                <!-- Main content -->
                <tr>
                  <td style="padding-bottom: 24px;">
                    <p style="margin: 0; font-size: 14px; line-height: 24px; color: #000;">
                      Click the button below to sign in to your ${appName} account. The link works once, for 15 minutes, in the browser you asked for it from.
                    </p>
                  </td>
                </tr>

                <!-- Button -->
                <tr>
                  <td style="padding-bottom: 32px;">
                    <a href="${magicLink}" style="display: inline-block; background-color: #000; color: #fff; font-size: 14px; font-weight: 500; text-decoration: none; padding: 12px 24px; border-radius: 5px;">Sign in</a>
                  </td>
                </tr>

                <!-- Link fallback -->
                <tr>
                  <td style="padding-bottom: 32px;">
                    <p style="margin: 0 0 8px 0; font-size: 14px; line-height: 24px; color: #666;">
                      Or copy and paste this URL into your browser:
                    </p>
                    <p style="margin: 0; font-size: 14px; line-height: 24px; color: #666; word-break: break-all;">
                      ${magicLink}
                    </p>
                  </td>
                </tr>

                <!-- Footer -->
                <tr>
                  <td style="border-top: 1px solid #eaeaea; padding-top: 24px;">
                    <p style="margin: 0; font-size: 12px; line-height: 20px; color: #666;">
                      If you didn't request this email, you can safely ignore it.
                    </p>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
        </table>
      </body>
    </html>
  `;

  const text = `Sign in to ${appName}

Click the link below to sign in to your account. It works once, for 15 minutes, in the browser you asked for it from.

${magicLink}

If you didn't request this email, you can safely ignore it.`;

  await sendEmail({
    to: email,
    subject: `Sign in to ${appName}`,
    html,
    text,
  });
}
