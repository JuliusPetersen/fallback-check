Wissensbasis: Nutzungslimits in Langdock (eigene Zusammenfassung der öffentlichen Langdock-Dokumentation, Stand 28.11.2026)

Wie Nutzung gemessen wird
- Gemessen werden nicht Nachrichten, sondern Tokens: die Tokens in Prompt und Antwort, multipliziert mit dem Tokenpreis des Modells.
- Stärkere Modelle, lange Chats, große Dateien und Werkzeuge wie Websuche verbrauchen mehr. Die Limits gelten auch für Document Editor, Company Knowledge, Deep Research und für Nachrichten in Builder-Chats wie dem Workflow Builder.
- Die Modellauswahl zeigt für jedes Modell eine Bewertung des Verbrauchs im Verhältnis zum durchschnittlichen Prompt (1,0x).
- Für Langdock Cloud nennt die Dokumentation keine feste Zahl von Nachrichten pro Modell.

Zwei Zeitfenster
- Session: 5 Stunden, beginnt mit der ersten Nachricht und setzt sich danach zurück.
- Woche: fest von Montag bis Montag, setzt sich jeden Montag zurück.
- Beide Fenster haben ein eigenes Limit. Die Dokumentation beschreibt keine Übertragung von ungenutztem Kontingent in ein späteres Fenster.

Wenn ein Limit erreicht ist
- Ist Extra Usage aktiviert und verfügbar, geht es mit dem gewählten Modell weiter. Extra Usage wird nach API-Preisen abgerechnet.
- Ohne verfügbare Extra Usage beantwortet ein Fallback-Modell die Nachrichten, bis das Fenster zurückgesetzt ist. In Langdock Cloud ohne eigene Schlüssel (BYOK) ist das GPT-6 Luna, sonst das Modell, das die Admins festgelegt haben. Ein Ausgabelimit des Workspaces kann den Fallback schon früher auslösen.
- Läuft gerade eine Antwort, wird der laufende Schritt auf dem gewählten Modell fertig. Der nächste Schritt nutzt Extra Usage oder das Fallback-Modell, oder die Antwort stoppt, wenn das Limit die Nutzung sperrt.
- Haben die Admins Nutzungsanfragen aktiviert, erscheint im Chat der Button "Request higher limits". Die Admins werden benachrichtigt und können Limits erhöhen oder den Plan ändern.

Verbrauch prüfen
- Der runde Indikator neben der Modellauswahl im Chat zeigt Session-Limit, Wochenverbrauch und gegebenenfalls Extra Usage.
- Außerdem unter Settings > Account > Usage.

Pläne und Agenten
- Ein Max-Sitz hat das Fünffache der Limits eines Standard-Sitzes.
- Admins oder Agent-Besitzer legen pro Agent fest, was beim Erreichen eines Limits passiert: "Switch model" (Standard, der Agent antwortet mit dem Fallback-Modell) oder "Block usage" (der Agent ist bis zum Zurücksetzen nicht nutzbar). Admins können Agenten außerdem ein eigenes Budget geben.
- Workflows und Workspace-API-Schlüssel zählen nicht gegen die persönlichen Limits. Sie haben eigene Obergrenzen, und die Modellnutzung in Workflows wird nach API-Preisen abgerechnet.

Quellen: docs.langdock.com/en/using-langdock/models-and-limits/usage-limits, /admin/manage-usage/extra-usage, /admin/manage-usage/plans, /admin/manage-agents/agent-limits (abgerufen am 28.11.2026).
