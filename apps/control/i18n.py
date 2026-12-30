"""Interface language: English by default, French on request.

Strings are written in English in the code; FRENCH maps each one to its
translation. The choice is kept in ~/.config/openparsec/ui.json.
"""
import json
from pathlib import Path

from gi.repository import GLib

LANGUAGES = {'en': 'English', 'fr': 'Français'}
FILE = Path(GLib.get_user_config_dir()) / 'openparsec' / 'ui.json'


def saved(key):
    """One of the panel's own choices, kept apart from the host's settings."""
    try:
        return json.loads(FILE.read_text()).get(key)
    except (OSError, ValueError, AttributeError):
        return None


def save(key, value):
    try:
        data = json.loads(FILE.read_text())
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    data[key] = value
    FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    FILE.write_text(json.dumps(data, indent=2) + '\n')


def load_language():
    value = saved('language')
    return value if value in LANGUAGES else 'en'


LANGUAGE = load_language()


def _(text):
    return FRENCH.get(text, text) if LANGUAGE == 'fr' else text


FRENCH = {
    'HDR → SDR · Tone mapped': 'HDR → SDR · Mappage tonal',
    'HDR tone mapping': 'Mappage tonal HDR',
    'Keeps bright details in the SDR stream. Local HDR and SDR displays stay unchanged. Turn off for brighter whites.':
        'Préserve les hautes lumières du flux SDR sans modifier les écrans locaux. Désactivez pour des blancs plus lumineux.',
    'Update the native host to enable HDR tone mapping.': 'Mettez à jour l’hôte natif pour activer le mappage tonal HDR.',
    'Connected displays': 'Écrans connectés', 'No connected displays.': 'Aucun écran connecté.',
    'Saved display offline': 'Écran enregistré hors ligne', 'Active': 'Actif', 'Disabled': 'Désactivé',
    'Primary': 'Principal', 'HDR → SDR stream': 'HDR → flux SDR', 'Desktop only': 'Bureau uniquement',
    'Setup': 'Installation', 'Native host required': 'Hôte natif requis',
    'Video hardware': 'Matériel vidéo', 'Encoder': 'Encodeur', 'Test hardware': 'Tester le matériel',
    'Testing hardware…': 'Test du matériel…', 'Unavailable': 'Indisponible',
    'Test H.264 and H.265 with synthetic frames. NVDEC tests decoding only.':
        'Teste H.264 et H.265 avec des images synthétiques. NVDEC teste uniquement le décodage.',
    'The native sign-in helper sends credentials directly to Parsec.':
        'L’assistant de connexion natif envoie vos identifiants directement à Parsec.',
    'Signed in.': 'Connexion réussie.', 'Sign-in cancelled or failed.': 'Connexion annulée ou échouée.',
    'Tray indicator unavailable.': 'Icône de notification indisponible.',
    'No second display connected.': 'Aucun deuxième écran connecté.',
    'Audio': 'Audio', 'Keyboard': 'Clavier', 'Mouse': 'Souris', 'Gamepad': 'Manette',
    'Stream only selected applications': 'Diffuser uniquement les applications sélectionnées',
    'Select apps while they are playing audio. You still hear them locally.':
        'Sélectionnez les applications pendant la lecture audio. Vous les entendez aussi sur ce PC.',
    'Audio unavailable: {}': 'Audio indisponible : {}',
    'No applications are playing audio.': 'Aucune application ne joue de son.',
    'Refresh app list': 'Actualiser la liste des applications',
    'Maximum guests': 'Nombre maximal de clients',
    'Settings applied.': 'Paramètres appliqués.',
    # window and service
    'Connecting to the service…': 'Connexion au service…',
    'Start': 'Démarrer', 'Stop': 'Arrêter', 'Restart': 'Redémarrer',
    'Unapplied changes. Applying restarts the service and disconnects the current session.':
        'Modifications non appliquées. Appliquer redémarre le service et déconnecte la session en cours.',
    'Cancel': 'Annuler', 'Apply': 'Appliquer',
    'Changes discarded.': 'Modifications annulées.',
    'Applying settings and restarting the service…': 'Application des réglages et redémarrage du service…',
    'Settings applied, service restarted.': 'Réglages appliqués, service redémarré.',
    'Could not apply: {}': 'Échec de l’application : {}',
    'Service started.': 'Service démarré.', 'Service stopped.': 'Service arrêté.', 'Service restarted.': 'Service redémarré.',
    'No terminal available for sudo.': 'Aucun terminal disponible pour sudo.',
    'Opened in a terminal: enter your password there.': 'Action ouverte dans un terminal : saisis ton mot de passe là-bas.',
    'Request sent to the host.': 'Demande envoyée à l’hôte.',
    # pages
    'Dashboard': 'Tableau de bord', 'Screens': 'Écrans', 'Profiles': 'Profils', 'Sessions': 'Sessions',
    'Log': 'Journal', 'Settings': 'Réglages',
    # dashboard
    'Parsec client': 'Client Parsec',
    'Main screen': 'Écran principal', 'Second screen': 'Second écran',
    'Screen mode: {}': 'Mode de l’écran : {}',
    'Not streamed': 'Non diffusé', 'Streaming off': 'Diffusion désactivée',
    'Target: {}  ·  {} Mbit/s max.  ·  {}': 'Cible : {}  ·  {} Mbit/s max.  ·  {}',
    'Live performance': 'Performances en direct',
    'Refreshed every 2 seconds while the window is open.': 'Mis à jour toutes les 2 secondes pendant que la fenêtre est ouverte.',
    'Off: you are asked for your password when you change settings or the service.':
        'Désactivé : votre mot de passe est demandé pour changer les réglages ou le service.',
    'Service not changed: {}': 'Service inchangé : {}',
    'Screen': 'Écran', 'Automatic': 'Automatique',
    'Always on: the session service uses Plasma’s clipboard.':
        'Toujours actif : le service de session utilise le presse-papiers de Plasma.',
    'NVENC load': 'Charge NVENC', 'Encoding': 'Encodage', 'Network latency': 'Latence réseau',
    'Encoder latency': 'Latence encodeur', 'Encoded streams': 'Flux encodés',
    'Sent: {}': 'Débit envoyé : {}',
    'Native': 'Natif', 'Native ({} Hz)': 'Natif ({} Hz)',
    # live state
    'Online  ·  {} session(s)': 'En ligne  ·  {} session(s)',
    'Online  ·  waiting for a client': 'En ligne  ·  en attente d’un client',
    'Service stopped or unreachable': 'Service arrêté ou injoignable',
    'Offline': 'Hors ligne', 'Waiting': 'En attente', 'Connecting…': 'Connexion…',
    'Clipboard: {}': 'Presse-papiers : {}',
    'active with the owner': 'actif avec le propriétaire', 'ready': 'prêt', 'inactive': 'inactif',
    '  ·  dual screen': '  ·  double écran',
    # screens
    'Mode of each screen, and the FPS, bitrate and codec of each stream. A stream never goes above its screen’s refresh rate.':
        'Mode de chaque écran, et FPS, débit et codec de chaque flux. Un flux ne dépasse jamais la fréquence de son écran.',
    'Reload screens': 'Relire les écrans',
    'Screens unreadable: {}': 'Écrans illisibles : {}',
    'not detected': 'non détecté',
    'Stream this screen': 'Diffuser cet écran',
    '   (current)': '   (actuel)',
    'Switch mode': 'Changer le mode',
    'Screen mode': 'Mode de l’écran',
    'Applied right away on this PC, with 15 s to confirm. ★ = recommended mode.':
        'Appliqué tout de suite sur ce PC, avec 15 s pour confirmer. ★ = mode conseillé.',
    'Stream FPS': 'FPS du flux',
    'Above {} Hz the stream stays capped at {} FPS.': 'Au-delà de {} Hz, le flux reste plafonné à {} FPS.',
    'Max bitrate (Mbit/s)': 'Débit maximal (Mbit/s)',
    'Suggested: 10 over the internet, 20 for desktop work, 50 for games, 100 on a cable. Any value works.':
        'Conseillé : 10 par Internet, 20 pour la bureautique, 50 pour les jeux, 100 par câble. Toute valeur est possible.',
    'Very high: the stream can stutter, freeze or become unusable, even on a fast network. Lower it if that happens.':
        'Très élevé : le flux peut saccader, se figer ou devenir inutilisable, même sur un réseau rapide. Baissez-le dans ce cas.',
    'Full colour range': 'Plage de couleurs complète',
    'Colours': 'Couleurs',
    'Follow the system': 'Suivre le système',
    'Open Parsec purple': 'Violet Open Parsec',
    'Try this if black looks grey in the Parsec app. If dark areas lose their detail instead, turn it off again.':
        'À essayer si le noir paraît gris dans l’application Parsec. Si les zones sombres perdent leurs détails, désactivez-la.',
    'Codec': 'Codec',
    'H.264  (most compatible)': 'H.264  (le plus compatible)',
    'HEVC / H.265  (better picture at the same bitrate)': 'HEVC / H.265  (meilleure image à débit égal)',
    'Falls back to H.264 if the Parsec client cannot decode HEVC.':
        'Repasse en H.264 si le client Parsec ne sait pas décoder le HEVC.',
    'Falls back to H.264 if the Parsec client does not offer HEVC for this screen. Experimental.':
        'Repasse en H.264 si le client Parsec ne propose pas le HEVC pour cet écran. Expérimental.',
    'Custom resolutions': 'Résolutions personnalisées',
    'Width': 'Largeur', 'Height': 'Hauteur', 'Hz': 'Hz',
    'Add and try': 'Ajouter et essayer',
    'Remove': 'Supprimer',
    'Restore my custom resolutions': 'Réactiver mes résolutions',
    'Added to the screen’s EDID (reduced blanking timings). They disappear when the PC restarts; one click brings them back. A screen may refuse a mode: you have 15 s to confirm.':
        'Ajoutées à l’EDID de l’écran (timings à blanking réduit). Elles disparaissent au redémarrage du PC ; un clic les réactive. Un écran peut refuser un mode : tu as 15 s pour confirmer.',
    'None yet.': 'Aucune pour l’instant.',
    'Not active since the last restart': 'Inactive depuis le dernier redémarrage',
    'Needs the one-time install (Settings page).': 'Nécessite l’installation unique (page Réglages).',
    'Updating the screen’s modes…': 'Mise à jour des modes de l’écran…',
    'The screen refused: {}': 'L’écran a refusé : {}',
    'Mode {} added.': 'Mode {} ajouté.',
    'Mode {} was added but the desktop does not list it: the screen or the link refused it.':
        'Mode {} ajouté, mais le bureau ne le propose pas : l’écran ou la liaison l’a refusé.',
    'At most 6 custom resolutions per screen.': 'Au plus 6 résolutions personnalisées par écran.',
    'Mode refused: {}': 'Mode refusé : {}',
    'Keep this display mode?': 'Garder ce mode d’affichage ?',
    'Revert': 'Revenir', 'Keep': 'Garder',
    '{} switches to {}.': '{} passe en {}.',
    'Reverting automatically in {} s.': 'Retour automatique dans {} s.',
    'Display mode saved.': 'Mode d’affichage enregistré.',
    'Previous mode restored.': 'Mode précédent rétabli.',
    'Display error: {}': 'Erreur d’affichage : {}',
    # profiles
    'A profile changes FPS, bitrate, codecs and dual screen in one click, then restarts the service. A personal profile can also remember the screen modes.':
        'Un profil change FPS, débit, codecs et double écran en un clic, puis redémarre le service. Un profil personnel peut aussi retenir les modes des écrans.',
    'Save the current settings as a profile': 'Enregistrer les réglages actuels comme profil',
    'Profile name': 'Nom du profil', 'Include the screen modes': 'Inclure les modes des écrans', 'Save': 'Enregistrer',
    '   (built-in)': '   (intégré)', 'Delete': 'Supprimer',
    'Main {} · {} Mbit/s': 'Principal {} · {} Mbit/s', 'Second {} · {} Mbit/s': 'Second {} · {} Mbit/s',
    'Second screen off': 'Second écran coupé', 'Modes: {}': 'Modes : {}',
    'Invalid or reserved profile name.': 'Nom de profil invalide ou réservé.',
    'Profile “{}” saved.': 'Profil « {} » enregistré.', 'Profile “{}” deleted.': 'Profil « {} » supprimé.',
    'Profile “{}” applied.': 'Profil « {} » appliqué.',
    'Profile “{}”: screen modes changed.': 'Profil « {} » : modes des écrans changés.',
    'Profile modes refused: {}': 'Modes du profil refusés : {}',
    'Gaming': 'Jeu', 'Desktop': 'Bureau', 'Weak connection': 'Connexion faible', 'Single screen': 'Un seul écran',
    # sessions
    'No client connected.': 'Aucun client connecté.', 'Remote client': 'Client distant',
    'Owner': 'Propriétaire', 'Guest': 'Invité', 'connected': 'connecté', 'connecting…': 'connexion…',
    'Disconnect': 'Déconnecter',
    'Parsec client connected': 'Client Parsec connecté', 'Parsec client disconnected': 'Client Parsec déconnecté',
    ' (owner)': ' (propriétaire)',
    # log
    'Filter…': 'Filtrer…', 'Hide repetitive lines': 'Masquer les lignes répétitives', 'Follow': 'Suivre',
    'Refresh': 'Actualiser', 'No lines.': 'Aucune ligne.',
    # settings
    'Host': 'Hôte', 'PC name': 'Nom du PC', 'Allow Parsec guests': 'Autoriser les invités Parsec',
    'Clipboard': 'Presse-papiers',
    'Text only, owner only. Takes effect immediately, no restart.':
        'Texte uniquement, réservé au propriétaire. Changement immédiat, sans redémarrage.',
    'Sync with my client': 'Synchroniser avec mon client',
    'Clipboard updated.': 'Presse-papiers mis à jour.', 'Could not change the clipboard.': 'Impossible de modifier le presse-papiers.',
    'Parsec account': 'Compte Parsec', 'Sign in to make this PC reachable in Parsec.': 'Connecte-toi pour rendre ce PC accessible dans Parsec.',
    'Sign in': 'Se connecter', 'Open the Parsec client': 'Ouvrir le client Parsec',
    'The official Parsec client is not installed.': 'Le client Parsec officiel n’est pas installé.',
    'Password-free actions': 'Actions sans mot de passe',
    'Active: settings, service and custom resolutions work without a password.':
        'Actif : réglages, service et résolutions personnalisées fonctionnent sans mot de passe.',
    'Inactive: each action opens a terminal for your password. A one-time install fixes that.':
        'Inactif : chaque action ouvre un terminal pour ton mot de passe. Une installation unique règle ça.',
    'Install (once)': 'Installer (une seule fois)',
    'Language': 'Langue', 'The window restarts in the chosen language.': 'La fenêtre redémarre dans la langue choisie.',
    # Wi-Fi power saving
    'Wi-Fi power saving detected': 'Économie d’énergie du Wi-Fi détectée', 'Wi-Fi power saving': 'Économie d’énergie du Wi-Fi',
    'It can freeze the stream for a moment, again and again.': 'Elle peut figer le flux un instant, à répétition.',
    'Turn off Wi-Fi power saving': 'Désactiver l’économie d’énergie du Wi-Fi',
    'Power saving can freeze the stream for a moment, again and again. Turning it off covers every Wi-Fi network on this PC and lasts after a restart. A laptop uses a little more battery.':
        'L’économie d’énergie peut figer le flux un instant, à répétition. La désactivation vaut pour tous les réseaux Wi-Fi de ce PC et reste après un redémarrage. Un portable consomme un peu plus de batterie.',
    'Keep Wi-Fi power saving off': 'Garder l’économie d’énergie désactivée',
    'Power saving is on': 'Économie d’énergie activée', 'Power saving is off': 'Économie d’énergie désactivée', 'Not on Wi-Fi': 'Pas en Wi-Fi',
    'Wi-Fi power saving not changed: {}': 'Économie d’énergie du Wi-Fi non modifiée : {}',
    'Wi-Fi power saving is on again.': 'L’économie d’énergie du Wi-Fi est réactivée.',
    'Wi-Fi power saving is off, now and after a restart.': 'L’économie d’énergie du Wi-Fi est désactivée, maintenant et après un redémarrage.',
    # updates
    'Updates': 'Mises à jour',
    'From this project’s GitHub releases, test versions included. Installing one asks for your password and disconnects the current session.':
        'Depuis les versions GitHub de ce projet, versions de test comprises. L’installation demande ton mot de passe et déconnecte la session en cours.',
    'Check for updates': 'Rechercher une mise à jour', 'Install {}': 'Installer {}', 'Install': 'Installer', 'Installed: {}': 'Installée : {}',
    'Only for the Arch package.': 'Seulement pour le paquet Arch.', 'Checking…': 'Recherche…', 'up to date': 'à jour',
    'Could not check: {}': 'Recherche impossible : {}', 'Install Open Parsec {}?': 'Installer Open Parsec {} ?',
    'The service restarts and anyone connected is disconnected. If you are connected through Parsec yourself, reconnect after a moment.':
        'Le service redémarre et toute personne connectée est déconnectée. Si tu es toi-même connecté via Parsec, reconnecte-toi après un instant.',
    'Not updated: {}': 'Mise à jour non effectuée : {}', 'Downloading and installing…': 'Téléchargement et installation…',
    # tray
    'Show Open Parsec': 'Afficher Open Parsec', 'Quit': 'Quitter',
    'Start the service': 'Démarrer le service', 'Stop the service': 'Arrêter le service',
}
