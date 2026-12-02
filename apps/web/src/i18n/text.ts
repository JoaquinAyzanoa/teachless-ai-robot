import type { Locale } from "../api/session";

export const text = {
  en: {
    title: "Robot Variants", intro: "Choose a robot and program", arm: "Robot arm", program: "Program",
    select: "Choose", open: "Open workspace", ready: "Workspace ready", welcome: "What would you like to do today?",
    workspace: "Workspace", chat: "Conversation", attach: "Attach STEP or photo", send: "Send",
    placeholder: "Describe the part change…", cancel: "Cancel job", retry: "Retry", connect: "Connecting…",
    attachment: "Attachment", empty: "Attach a STEP file or a photo of a drawing to start.",
    accept: "Accept", reject: "Reject", comment: "Send comments", observation: "Review comment",
    pending: "Awaiting review", operation: "Operation", working: "Working", complete: "Completed",
    cancelled: "Cancelled", failure: "Operation failed", uploadError: "Could not upload the attachment",
    actionError: "Could not complete the action", status: "Job status",
    modelView: "3D part", resetView: "Reset view", viewerError: "The 3D viewer is unavailable",
    preparingMesh: "Preparing the 3D preview…", original: "Original", face: "Face",
    sketch: "Drawing photo", missingMeasures: "Missing measurements", measuresSaved: "Measurements saved",
    unit: "Unit", through: "Through hole",
    compare: "Compare reconstruction", closeComparison: "Return to original",
    reconstruction: "Reconstruction", measuredDifference: "Measured difference",
    drawing: "Dimensioned drawing", showDrawing: "Show drawing", showSource: "Return to source",
    stepError: "The STEP preview could not be opened. Check the job details in the conversation.",
  },
  de: {
    title: "Robotervarianten", intro: "Roboter und Programm auswählen", arm: "Roboterarm", program: "Programm",
    select: "Auswählen", open: "Arbeitsbereich öffnen", ready: "Arbeitsbereich bereit", welcome: "Was möchten Sie heute tun?",
    workspace: "Arbeitsbereich", chat: "Unterhaltung", attach: "STEP-Datei oder Foto anhängen", send: "Senden",
    placeholder: "Änderung am Bauteil beschreiben…", cancel: "Auftrag abbrechen", retry: "Erneut versuchen", connect: "Verbindung wird hergestellt…",
    attachment: "Anhang", empty: "Hängen Sie eine STEP-Datei oder das Foto einer Zeichnung an.",
    accept: "Freigeben", reject: "Ablehnen", comment: "Kommentar senden", observation: "Kommentar zur Prüfung",
    pending: "Prüfung ausstehend", operation: "Vorgang", working: "In Bearbeitung", complete: "Abgeschlossen",
    cancelled: "Abgebrochen", failure: "Vorgang fehlgeschlagen", uploadError: "Anhang konnte nicht hochgeladen werden",
    actionError: "Die Aktion konnte nicht ausgeführt werden", status: "Auftragsstatus",
    modelView: "3D-Bauteil", resetView: "Ansicht zurücksetzen", viewerError: "Die 3D-Ansicht ist nicht verfügbar",
    preparingMesh: "3D-Vorschau wird vorbereitet…", original: "Original", face: "Fläche",
    sketch: "Foto der Zeichnung", missingMeasures: "Fehlende Maße", measuresSaved: "Maße gespeichert",
    unit: "Einheit", through: "Durchgangsbohrung",
    compare: "Rekonstruktion vergleichen", closeComparison: "Zum Original zurück",
    reconstruction: "Rekonstruktion", measuredDifference: "Gemessene Abweichung",
    drawing: "Bemaßte Zeichnung", showDrawing: "Zeichnung öffnen", showSource: "Zurück zur Vorlage",
    stepError: "Die STEP-Vorschau konnte nicht geöffnet werden. Prüfen Sie die Auftragsdetails im Chat.",
  },
} satisfies Record<Locale, Record<string, string>>;

export type Copy = typeof text.en;
