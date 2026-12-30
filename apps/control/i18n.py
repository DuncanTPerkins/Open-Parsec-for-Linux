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
    from control import atomic
    atomic(FILE, json.dumps(data, indent=2) + '\n')


def load_language():
    value = saved('language')
    return value if value in LANGUAGES else 'en'


LANGUAGE = load_language()


def _(text):
    return FRENCH.get(text, text) if LANGUAGE == 'fr' else text


FRENCH = {
    'Screen access': 'Accès aux écrans', 'Check access': 'Vérifier l’accès',
    'Set up sharing': 'Configurer le partage', 'Manage access': 'Gérer l’accès',
    'Streaming access': 'Accès à la diffusion', 'Screen sharing': 'Partage d’écran',
    'Start and share': 'Démarrer et partager', 'Request access': 'Demander l’accès',
    'Start hosting': 'Démarrer l’hébergement', 'Ready to stream': 'Prêt à diffuser',
    'Host running': 'Hôte en marche', 'Host stopped': 'Hôte arrêté',
    'No screens shared': 'Aucun écran partagé', 'Starting host…': 'Démarrage de l’hôte…',
    'Start sharing': 'Partager', 'Confirm monitors': 'Confirmer les écrans',
    'Keyboard and mouse': 'Clavier et souris', 'Forget access': 'Oublier l’accès',
    'Sync clipboard text with owner': 'Synchroniser le texte avec le propriétaire',
    'Remember sharing permissions': 'Mémoriser les autorisations de partage',
    'Share up to two monitors after you sign in. No administrator access required.':
        'Partagez jusqu’à deux écrans après connexion, sans droits d’administration.',
    'Host at boot and change display modes. Requires a native package and administrator approval.':
        'Hébergez dès le démarrage et changez de mode d’affichage. Un paquet natif et l’accord d’un administrateur sont requis.',
    'Apply and start': 'Appliquer et démarrer',
    'Apply the new capture settings before sharing.': 'Appliquez les réglages de capture avant le partage.',
    'Review the system check before connecting.': 'Vérifiez le système avant de vous connecter.',
    'Start the host to accept connections.': 'Démarrez l’hôte pour accepter les connexions.',
    'Save your sign-in to enable automatic startup.': 'Enregistrez votre connexion pour activer le démarrage automatique.',
    'Automatic sharing also needs a saved screen permission.':
        'Le partage automatique nécessite aussi une autorisation d’écran mémorisée.',
    'The desktop may reuse your saved screens. Forget access to choose again.':
        'Le bureau peut réutiliser les écrans enregistrés. Oubliez l’accès pour les choisir à nouveau.',
    'Choose one monitor in the desktop dialog.': 'Choisissez un écran dans la fenêtre du bureau.',
    'Choose one or two monitors in the desktop dialog.': 'Choisissez un ou deux écrans dans la fenêtre du bureau.',
    'Choose screens in the desktop dialog…': 'Choisissez les écrans dans la fenêtre du bureau…',
    'Keyboard and mouse access is unavailable.': 'Le clavier et la souris ne sont pas disponibles.',
    'Clipboard sync requires keyboard and mouse access.':
        'La synchronisation du presse-papiers nécessite l’accès au clavier et à la souris.',
    'Audio includes all apps on the selected output.': 'Le son inclut toutes les applications sur la sortie choisie.',
    'If allowed, sharing stays active between connections and resumes when hosting starts.':
        'Si le bureau l’autorise, le partage reste actif entre les connexions et reprend au démarrage de l’hôte.',
    'Sharing ends on disconnect or after two minutes without a client.':
        'Le partage prend fin à la déconnexion ou après deux minutes sans client.',
    'Only selected monitors are shared. Only the owner can see the second screen.':
        'Seuls les écrans sélectionnés sont partagés. Le second écran est réservé au propriétaire.',
    'Stop sharing and remove the saved screen permission from Parallax?':
        'Arrêter le partage et supprimer l’autorisation d’écran enregistrée dans Parallax ?',
    'Stop sharing to change permissions.': 'Arrêtez le partage pour modifier les autorisations.',
    'Sharing settings changed. Review access and try again.': 'Les réglages ont changé. Vérifiez l’accès et réessayez.',
    'The host did not connect. Check the host and try again.': 'Échec de la connexion. Vérifiez l’hôte et réessayez.',
    'Finish host setup.': 'Terminez la configuration de l’hôte.',
    'Check the host installation.': 'Vérifiez l’installation de l’hôte.',
    'Sign in to Parsec.': 'Connectez-vous à Parsec.', 'Start hosting.': 'Démarrez l’hébergement.',
    'Start hosting and choose screens.': 'Démarrez l’hôte et choisissez les écrans.',
    'Restart the host to apply capture and approval settings.':
        'Redémarrez l’hôte pour appliquer les réglages de capture et d’approbation.',
    'The screen sharing portal is unavailable.': 'Le portail de partage d’écran est indisponible.',
    'Confirm which monitors to share.': 'Confirmez les écrans à partager.',
    'Grant screen sharing access.': 'Autorisez le partage d’écran.',
    'Grant keyboard and mouse access.': 'Autorisez le clavier et la souris.',
    'Check desktop audio access.': 'Vérifiez l’accès au son du bureau.',
    'Grant text clipboard access.': 'Autorisez le partage du texte du presse-papiers.',
    'Sharing permission is temporary. The desktop may ask again.':
        'Le partage est temporaire. Le bureau peut redemander votre autorisation.',
    'Save your sign-in to host at login.': 'Enregistrez votre connexion pour héberger à l’ouverture de session.',
    'Standard': 'Standard', 'Enhanced': 'Avancé',
    'Host from this computer': 'Héberger depuis cet ordinateur',
    'Choose how Parallax can access your desktop. You can switch later from Host.':
        'Choisissez comment Parallax peut accéder à votre bureau. Vous pourrez changer de mode dans Hôte.',
    'Share a screen from your signed-in desktop. You choose whether to allow input, audio and clipboard access. No administrator password required.':
        'Partagez un écran de votre session. Vous pouvez autoriser la saisie, le son et le presse-papiers. Aucun mot de passe administrateur requis.',
    'Host at boot, stream two monitors and change display modes. Requires a native package and administrator approval.':
        'Hébergez dès le démarrage, diffusez deux écrans et changez les modes d’affichage. Nécessite un paquet natif et une autorisation administrateur.',
    'Set up Standard': 'Configurer le mode standard', 'Set up Enhanced': 'Configurer le mode avancé',
    'Switch to Standard': 'Passer au mode standard', 'Switch to Enhanced': 'Passer au mode avancé',
    'Install Enhanced hosting': 'Installer le mode avancé', 'Configure host': 'Configurer l’hôte',
    'Configure Enhanced hosting': 'Configurer le mode avancé', 'Standard hosting': 'Hébergement standard',
    'Open the bundled package in your software manager, approve installation, then return here.':
        'Ouvrez le paquet fourni dans votre gestionnaire de logiciels, autorisez son installation puis revenez ici.',
    'Drag the highlighted file into Octopi or Pamac, or select it with your software manager’s local package installer.':
        'Glissez le fichier dans Octopi ou Pamac, ou installez-le comme paquet local avec votre gestionnaire de logiciels.',
    'Show package': 'Afficher le paquet', 'Open installer': 'Ouvrir le programme d’installation',
    'Waiting for the desktop agent…': 'En attente de l’agent du bureau…',
    'Administrator approval assigns this computer’s hosting service to your account. Leave boot hosting off to start manually.':
        'L’autorisation administrateur attribue ce service à votre compte. Laissez le démarrage automatique désactivé pour le lancer manuellement.',
    'Start hosting at login': 'Lancer l’hébergement à la connexion',
    'A saved sign-in and a remembered screen permission are needed for automatic sharing. Your desktop may ask again.':
        'Le partage automatique exige un compte et une autorisation enregistrés. Le bureau peut redemander votre accord.',
    'Start hosting, then choose a screen in the desktop sharing dialog.':
        'Démarrez l’hébergement puis choisissez un écran dans la fenêtre de partage du bureau.',
    'Share one SDR screen at its source resolution. The desktop and encoder determine the available frame rate. Temporary shares end on disconnect or after two minutes without a client.':
        'Partagez un écran SDR à sa résolution d’origine. Le bureau et l’encodeur déterminent la cadence. Un partage temporaire prend fin à la déconnexion ou après deux minutes sans client.',
    'Remember this screen': 'Mémoriser cet écran', 'Stop and forget': 'Arrêter et oublier',
    'Sharing permission saved': 'Autorisation de partage enregistrée',
    'Sync text clipboard with owner': 'Synchroniser le texte du presse-papiers avec le propriétaire',
    'Your desktop can save the selected screen and permissions, including input, audio and clipboard. Sharing stays ready between connections and resumes when hosting starts.':
        'Votre bureau peut mémoriser l’écran et les autorisations de saisie, de son et de presse-papiers. Le partage reste disponible entre les connexions et reprend au démarrage.',
    'The sign-in window sends your details directly to Parsec.': 'La fenêtre de connexion transmet vos identifiants directement à Parsec.',
    'Waiting for a screen': 'En attente d’un écran', 'Apply startup settings': 'Appliquer les paramètres de démarrage',
    'This run only': 'Cette session uniquement', 'Desktop sharing dialog': 'Fenêtre de partage du bureau',
    'Signed in for this run. The desktop keyring is unavailable.': 'Connecté pour cette session uniquement. Le trousseau du bureau est indisponible.',
    'Need access before login?': 'Besoin d’un accès avant la connexion ?', 'Prefer desktop sharing?': 'Préférez-vous le partage du bureau ?',
    'Checking saved sharing permission…': 'Vérification de l’autorisation enregistrée…',
    'Stop hosting before switching modes.': 'Arrêtez l’hébergement avant de changer de mode.',
    'Stop hosting before changing the installation.': 'Arrêtez l’hébergement avant de modifier l’installation.',
    'This unofficial app sends your details directly to https://kessel-api.parsec.app. Only the session is saved in the desktop keyring when available.':
        'Cette application non officielle envoie vos identifiants directement à https://kessel-api.parsec.app. Seule la session est enregistrée dans le trousseau du bureau, si disponible.',
    'The running host has different capture or approval settings. Stop hosting and apply your settings before connecting.':
        'Les paramètres de capture ou de confirmation de l’hôte actif sont différents. Arrêtez l’hébergement et appliquez les réglages avant de vous connecter.',
    'Account #{}': 'Compte n° {}',
    'All devices signed into account #{} will skip approval after you apply settings. Guest limits still apply.':
        'Après application, tous les appareils connectés au compte n° {} seront dispensés de confirmation. Les limites d’invités restent en vigueur.',
    'Allow once': 'Autoriser une fois',
    'Application audio needs a running PulseAudio or PipeWire Pulse server and pactl.':
        'Le son par application nécessite un serveur PulseAudio ou PipeWire Pulse actif ainsi que pactl.',
    'Apply portal capture and start hosting before sharing.': 'Appliquez la capture par portail et démarrez l’hébergement avant de partager.',
    'Ask before accepting connections': 'Demander confirmation avant chaque connexion',
    'Audio drops': 'Pertes audio', 'Audio encoding': 'Encodage audio', 'Audio sent': 'Son envoyé',
    'Capture': 'Capture', 'Capture to encode': 'Capture et encodage',
    'Choose a screen before connecting.': 'Choisissez un écran avant de vous connecter.',
    'Choose a screen in the system dialog…': 'Choisissez un écran dans la fenêtre du système…',
    'Choose screen': 'Choisir un écran', 'Clear history': 'Effacer l’historique',
    'Client decoding': 'Décodage client', 'Colour': 'Couleur', 'Congestion events': 'Saturations',
    'Connect from another device to test remote access.': 'Connectez-vous depuis un autre appareil pour tester l’accès distant.',
    'Connecting to Parsec…': 'Connexion à Parsec…', 'Connection approval': 'Autorisation de connexion',
    'Connection request': 'Demande de connexion', 'Delivered': 'Débit reçu', 'Deny': 'Refuser',
    'Desktop agent': 'Agent de bureau',
    'Direct capture supports unattended access. The desktop dialog lets you consent to each share.':
        'La capture directe permet l’accès sans surveillance. La boîte de dialogue du bureau vous permet d’autoriser chaque partage.',
    'Displays': 'Écrans', 'Dropped frames': 'Images perdues', 'Encrypted': 'Chiffrée',
    'Expires in {} s': 'Expire dans {} s', 'Host running · Parsec offline': 'Hôte actif · Parsec hors ligne',
    'Install FFmpeg on the host to run the video tests.': 'Installez FFmpeg sur l’hôte pour effectuer les tests vidéo.',
    'Keep this panel running to approve requests, including your own. Unanswered requests expire after 20 seconds. Trust a connected account in Sessions to skip approval on all its devices.':
        'Gardez ce panneau ouvert pour autoriser les demandes, y compris les vôtres. Sans réponse, elles expirent au bout de 20 secondes. Dans Sessions, faites confiance à un compte connecté pour autoriser tous ses appareils.',
    'Managed by your distribution': 'Géré par votre distribution',
    'Native PipeWire capture requires pw-cat and WirePlumber’s wpctl on the host.':
        'La capture PipeWire native nécessite pw-cat et wpctl de WirePlumber sur l’hôte.',
    'Include audio': 'Inclure le son',
    'Includes all applications routed to the configured audio source.':
        'Inclut toutes les applications dirigées vers la source audio configurée.',
    'With input enabled, the picture fills 16∶9 to match the pointer position.':
        'Avec les commandes à distance, l’image remplit le cadre 16∶9 pour suivre la position du pointeur.',
    'Packets sent': 'Paquets envoyés', 'Parsec connection': 'Connexion à Parsec',
    'PipeWire records the default output. Automatic prefers the PulseAudio mixer when available.':
        'PipeWire capture la sortie par défaut. Le mode automatique privilégie le mixeur PulseAudio s’il est disponible.',
    'Protocol': 'Protocole', 'Recent connection events': 'Historique des connexions',
    'Request keyboard and mouse': 'Demander le clavier et la souris', 'Retransmits': 'Retransmissions',
    'Revoke this host’s saved session and stop hosting. Connected clients will be disconnected.':
        'Révoquer la session enregistrée et arrêter l’hébergement. Les clients connectés seront déconnectés.',
    'Revoking the saved session…': 'Révocation de la session enregistrée…', 'Saved session': 'Session enregistrée',
    'Screen capture': 'Capture d’écran',
    'Selected applications use the PulseAudio mixer.': 'Les applications sélectionnées utilisent le mixeur PulseAudio.',
    'Sent FPS': 'Images/s envoyées', 'Shared screen': 'Écran partagé', 'Sharing with input': 'Partage avec contrôle',
    'Sharing · view only': 'Partage · affichage seul', 'Sign in to save a session': 'Connectez-vous pour enregistrer une session',
    'Sign out': 'Se déconnecter', 'Sign out of Parsec?': 'Se déconnecter de Parsec ?',
    'Sign-out could not be confirmed. Check the host and your Parsec account.':
        'Déconnexion non confirmée. Vérifiez l’hôte et votre compte Parsec.',
    'Signed out. Hosting stopped.': 'Compte déconnecté. Hébergement arrêté.',
    'Software H.264': 'H.264 logiciel',
    'Software encoding uses H.264 up to 60 FPS and can increase CPU load.':
        'L’encodage logiciel utilise H.264 à 60 images/s maximum et peut solliciter davantage le processeur.',
    'Stop sharing': 'Arrêter le partage', 'Stopping screen sharing…': 'Arrêt du partage d’écran…',
    'The host needs the ScreenCast portal and GStreamer PipeWire support.':
        'L’hôte nécessite le portail ScreenCast et la prise en charge de PipeWire par GStreamer.',
    'The host uses an incompatible API. Update the panel or host.':
        'L’hôte utilise une API incompatible. Mettez le panneau ou l’hôte à jour.',
    'This host supports basic controls. Update the host to enable approval and detailed connection diagnostics.':
        'Cet hôte gère les commandes de base. Mettez-le à jour pour activer la confirmation et le diagnostic détaillé des connexions.',
    'Totals across clients, with the slowest frame rate and highest latency.':
        'Totaux de tous les clients, avec la fréquence d’images la plus basse et la latence la plus élevée.',
    'Trust account': 'Faire confiance', 'Trust this account?': 'Faire confiance à ce compte ?',
    'Trusted account #{}': 'Compte de confiance n° {}', 'Use the desktop sharing dialog': 'Utiliser le portail du bureau',
    'Use your software manager for host updates and removal.':
        'Utilisez votre gestionnaire de logiciels pour mettre à jour ou désinstaller l’hôte.',
    'View only': 'Affichage seul',
    'Administrator approval was cancelled.': 'L’autorisation de l’administrateur a été annulée.',
    'Appearance': 'Apparence', 'Light': 'Clair', 'Dark': 'Sombre', 'Online': 'En ligne',
    'Applications': 'Applications', 'Please wait…': 'Patientez…', 'Delete profile?': 'Supprimer le profil ?',
    'Connected clients and their input permissions will appear here.':
        'Les clients connectés et leurs autorisations de saisie apparaîtront ici.',
    'Stream FPS is capped at the screen refresh rate. HEVC falls back to H.264 for incompatible clients.':
        'Le débit d’images est limité à la fréquence de l’écran. Si le client ne prend pas en charge HEVC, le flux passe en H.264.',
    'Sign in to Parsec': 'Se connecter à Parsec', 'Email': 'Adresse e-mail', 'Password': 'Mot de passe',
    '2FA code (optional)': 'Code de vérification (facultatif)',
    'Approval cancelled or session installation failed.': 'Autorisation annulée ou échec de l’installation de la session.',
    'Signing in restarts hosting and disconnects clients.': 'La connexion redémarre l’hébergement et déconnecte les clients.',
    'This unofficial helper sends your details directly to https://kessel-api.parsec.app. Administrator approval saves the session on this PC.':
        'Cet outil non officiel envoie vos identifiants directement à https://kessel-api.parsec.app. L’autorisation de l’administrateur enregistre la session sur ce PC.',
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
    'DMA-BUF active': 'DMA-BUF actif',
    'DMA-BUF off · System memory': 'DMA-BUF désactivé · Mémoire système',
    'DMA-BUF available · Idle': 'DMA-BUF disponible · En attente',
    'System memory · Idle': 'Mémoire système · En attente',
    'Checking DMA-BUF…': 'Vérification de DMA-BUF…',
    'DMA-BUF status unavailable': 'État de DMA-BUF indisponible',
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
    'Parallax purple': 'Violet Parallax',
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
    'Could not check: {}': 'Recherche impossible : {}', 'Install Parallax {}?': 'Installer Parallax {} ?',
    'The service restarts and anyone connected is disconnected. If you are connected through Parsec yourself, reconnect after a moment.':
        'Le service redémarre et toute personne connectée est déconnectée. Si tu es toi-même connecté via Parsec, reconnecte-toi après un instant.',
    'Not updated: {}': 'Mise à jour non effectuée : {}', 'Downloading and installing…': 'Téléchargement et installation…',
    # host setup
    'Active displays': 'Écrans actifs',
    'Apply or discard your changes first.': 'Appliquez ou annulez d’abord vos modifications.',
    'Check PipeWire or PulseAudio': 'Vérifiez PipeWire ou PulseAudio',
    'Check again': 'Vérifier à nouveau',
    'Check required': 'À vérifier',
    'Check the uinput module': 'Vérifiez le module uinput',
    'Checking this computer…': 'Vérification de cet ordinateur…',
    'Close': 'Fermer',
    'Use system title bar': 'Utiliser la barre de titre du système',
    'Minimize': 'Réduire', 'Maximize': 'Agrandir', 'Restore': 'Restaurer',
    'Connected': 'Connecté',
    'Connected clients will be disconnected.': 'Les clients connectés seront déconnectés.',
    'Could not check the host': 'Impossible de vérifier l’hôte',
    'Desktop audio': 'Son du bureau',
    'Desktop companion': 'Assistant du bureau',
    'Device present': 'Périphérique présent',
    'Host connected': 'Hôte connecté',
    'Host connection': 'Connexion à l’hôte',
    'Host files': 'Fichiers de l’hôte',
    'Host found': 'Hôte détecté',
    'Host removed. Your settings and saved sign-in are still on this PC.': 'Hôte désinstallé. Vos réglages et votre session enregistrée restent sur ce PC.',
    'Hosting service': 'Service d’hébergement',
    'Hosting will start at boot.': 'L’hébergement démarrera au démarrage du PC.',
    'Hosting will start on demand.': 'L’hébergement démarrera à la demande.',
    'Idle': 'Au repos',
    'Includes the streaming service, session helper and desktop controls. Your software manager may install missing dependencies.': 'Inclut le service de diffusion, l’assistant de session et les commandes du bureau. Votre gestionnaire de logiciels peut installer les dépendances manquantes.',
    'Install host': 'Installer l’hôte',
    'Install the bundled host and its dependencies with administrator approval. Your active local account will be allowed to control hosting and apply settings without a password.': 'Installer l’hôte fourni et ses dépendances avec l’autorisation de l’administrateur. Votre compte local actif pourra contrôler l’hébergement et appliquer les réglages sans mot de passe.',
    'Keep your settings and saved sign-in while replacing the host and its helpers.': 'Remplacez l’hôte et ses assistants en conservant vos réglages et votre session enregistrée.',
    'Leave this off to start manually and stop when you quit the panel.': 'Laissez cette case décochée pour démarrer manuellement et arrêter en quittant le panneau.',
    'Local checks only. Connect from another device to test remote access.': 'Vérifications locales uniquement. Connectez-vous depuis un autre appareil pour tester l’accès à distance.',
    'Manage installation': 'Gérer l’installation',
    'Managed by pacman': 'Géré par pacman',
    'Not installed': 'Non installé',
    'Older installation': 'Ancienne installation',
    'Parallax host {}': 'Hôte Parallax {}',
    'Open dashboard': 'Ouvrir le tableau de bord',
    'Passed': 'Réussi',
    'Reconnect': 'Reconnecter',
    'Reinstall host': 'Réinstaller l’hôte',
    'Reinstalling or uninstalling disconnects clients. Your settings and saved sign-in are kept.': 'La réinstallation ou la désinstallation déconnecte les clients. Vos réglages et votre session enregistrée seront conservés.',
    'Remote input': 'Périphériques distants',
    'Repair the host': 'Réparer l’hôte',
    'Session helper': 'Assistant de session',
    'Set up this computer': 'Configurer cet ordinateur',
    'Sign in again': 'Se reconnecter',
    'Socket available': 'Socket disponible',
    'Start host': 'Démarrer l’hôte',
    'Start hosting at boot': 'Héberger au démarrage du PC',
    'Start the session helper and the streaming service. You can stop them from the header.': 'Lancez l’assistant de session et le service de diffusion. Vous pourrez les arrêter depuis la barre de titre.',
    'Starting the host…': 'Démarrage de l’hôte…',
    'Step 1 of 3 · Install the host, sign in to Parsec, then start hosting.': 'Étape 1 sur 3 · Installez l’hôte, connectez-vous à Parsec puis lancez l’hébergement.',
    'Step 2 of 3 · Sign in to Parsec': 'Étape 2 sur 3 · Connexion à Parsec',
    'Step 3 of 3 · Start hosting': 'Étape 3 sur 3 · Démarrage de l’hôte',
    'Still waiting for the host. Check the log or sign in again.': 'En attente de l’hôte. Consultez le journal ou reconnectez-vous.',
    'Stop hosting and remove the native service, helpers and permissions. The Flatpak, settings, saved sign-in and system dependencies stay installed.': 'Arrêter l’hébergement et supprimer le service natif, les assistants et les autorisations. Le Flatpak, les réglages, la session enregistrée et les dépendances sont conservés.',
    'Stopped on demand': 'Arrêté à la demande',
    'System check': 'Vérification du système',
    'Test video hardware': 'Tester le matériel vidéo',
    'The local service is responding. Review the checks below before connecting from another computer.': 'Le service local répond. Vérifiez les résultats ci-dessous avant de vous connecter depuis un autre ordinateur.',
    'The native sign-in window sends your details to Parsec. Approve saving the session on this computer.': 'La fenêtre de connexion native envoie vos identifiants à Parsec. Autorisez l’enregistrement de la session sur cet ordinateur.',
    'This removes the open-parsec package with pacman.': 'Cette opération supprime le paquet open-parsec avec pacman.',
    'Try again': 'Réessayer',
    'Uninstall host': 'Désinstaller l’hôte',
    'Unreachable': 'Injoignable',
    'Update host': 'Mettre à jour l’hôte',
    'Update the host': 'Mettre à jour l’hôte',
    'Update the package in your software manager or uninstall it here before installing the bundled host.': 'Mettez le paquet à jour dans votre gestionnaire de logiciels ou désinstallez-le ici pour installer l’hôte fourni.',
    'Waiting for approval and installing the host…': 'En attente de l’autorisation et installation de l’hôte…',
    'Waiting for approval and removing the host…': 'En attente de l’autorisation et désinstallation de l’hôte…',
    'Waiting for sign-in…': 'En attente de la connexion…',
    'Waiting for start': 'En attente du démarrage',
    'Wayland session': 'Session Wayland',
    'Host setup': 'Configuration de l’hôte',
    'Wait for host setup to finish.': 'Attendez la fin de la configuration de l’hôte.',
    'Failed': 'Échec',
    'Inactive': 'Inactif',
    'Activating': 'Démarrage',
    'Deactivating': 'Arrêt',
    # tray
    'Updated every 2 seconds on the dashboard and in the tray during a stream.':
        'Actualisé toutes les 2 secondes sur le tableau de bord et dans la zone de notification pendant la diffusion.',
    'System tray': 'Zone de notification', 'Hide to tray': 'Masquer dans la zone de notification',
    'Open app': 'Ouvrir l’application', 'Restart host': 'Redémarrer l’hôte',
    'Minimize to the system tray': 'Réduire dans la zone de notification',
    'Keep running in the tray when the window closes': 'Rester dans la zone de notification à la fermeture de la fenêtre',
    'Hiding the panel keeps hosting active. Choose Quit from the tray to stop hosting.':
        'Masquer le panneau laisse l’hébergement actif. Choisissez Quitter dans la zone de notification pour l’arrêter.',
    'Click the icon to open the panel. Right-click for host controls or Quit. Quitting leaves hosting active.':
        'Cliquez sur l’icône pour ouvrir le panneau. Un clic droit permet de gérer l’hôte ou de quitter. L’hébergement reste actif.',
    'No system tray detected. On GNOME, enable an AppIndicator extension to use these options.':
        'Aucune zone de notification détectée. Sous GNOME, activez une extension AppIndicator pour utiliser ces options.',
    'Show Parallax': 'Afficher Parallax', 'Quit': 'Quitter',
    'Start the service': 'Démarrer le service', 'Stop the service': 'Arrêter le service',
    'Home': 'Accueil',
    'Stream': 'Diffusion',
    'Access': 'Accès',
    'Permissions': 'Autorisations',
    'General': 'Général',
    'Hosting': 'Hébergement',
    'Diagnostics': 'Diagnostic',
    'Stop hosting': 'Arrêter l’hébergement',
    'Host actions': 'Actions de l’hôte',
    'View connection details': 'Voir la connexion',
    'View session': 'Voir la session',
    'Screen access saved': 'Accès à l’écran enregistré',
    'Screen sharing unavailable': 'Partage d’écran indisponible',
    'Sharing paused': 'Partage en pause',
    'Streaming · reconnecting to Parsec': 'Diffusion · reconnexion à Parsec',
    '{} active sessions': '{} sessions actives',
    'Parsec offline': 'Parsec hors ligne',
    'Waiting for a connection to Parsec.': 'En attente de la connexion à Parsec.',
    'Check host': 'Vérifier l’hôte',
    'Starting…': 'Démarrage…',
    'Choose a screen to share': 'Choisissez un écran à partager',
    'Resume screen sharing.': 'Reprendre le partage d’écran.',
    'Restoring screen access…': 'Restauration de l’accès à l’écran…',
    'Waiting for displays…': 'En attente des écrans…',
    'The desktop ended screen sharing. Choose a screen again.': 'Le bureau a arrêté le partage. Choisissez à nouveau un écran.',
    'Checking monitor streams and input…': 'Vérification des flux et des périphériques de saisie…',
    'Do not share': 'Ne pas partager',
    'Removing saved permission…': 'Suppression de l’autorisation…',
    'Allow the desktop to remember this choice. Sharing resumes when hosting starts.': 'Autorisez le bureau à mémoriser ce choix. Le partage reprend au démarrage de l’hôte.',
    'Resume with your saved screens. To choose different screens, forget access first.': 'Reprenez avec les écrans enregistrés. Pour en choisir d’autres, oubliez d’abord l’accès.',
    'Standard · Recommended': 'Standard · Recommandé',
    'Host before login. Requires a native package and administrator approval.': 'Hébergement avant la connexion. Un paquet natif et l’autorisation de l’administrateur sont requis.',
    'Open Home': 'Ouvrir l’accueil',
    'Check your connection on Home.': 'Vérifiez la connexion à l’accueil.',
    'Open log': 'Ouvrir le journal',
    'Opening the desktop installer…': 'Ouverture du programme d’installation…',
    'Disable automatic startup?': 'Désactiver le démarrage automatique ?',
    'Disable hosting at login before switching to Enhanced.': 'Désactivez l’hébergement à la connexion avant de passer au mode avancé.',
    'Disable Enhanced hosting at boot before switching to Standard.': 'Désactivez l’hébergement avancé au démarrage avant de passer au mode standard.',
    'Disable and switch': 'Désactiver et changer',
    'Could not disable automatic startup.': 'Impossible de désactiver le démarrage automatique.',
    'Could not verify automatic startup.': 'Impossible de vérifier le démarrage automatique.',
    'Invalid hosting mode.': 'Mode d’hébergement incorrect.',
    'Waiting for approval…': 'En attente d’autorisation…',
    'Waiting for the desktop…': 'En attente du bureau…',
    'Hosting stopped': 'Hébergement arrêté',
    'Hosting stopped.': 'Hébergement arrêté.',
    'Restart required': 'Redémarrage requis',
    'Applying changes restarts hosting.': 'Appliquer les modifications redémarre l’hébergement.',
    'Unapplied changes': 'Modifications en attente',
    'Applying settings…': 'Application des paramètres…',
    'Saving settings…': 'Enregistrement des paramètres…',
    'Review settings': 'Vérifier les paramètres',
    'Review recovered settings': 'Vérifiez les paramètres restaurés',
    'Recover host settings': 'Récupérer les paramètres de l’hôte',
    'Cannot read stream settings: {}': 'Lecture des paramètres impossible\xa0: {}',
    'Settings could not be read. Hosting is stopped. The old file will be kept for recovery.': 'Lecture des paramètres impossible. L’hébergement est arrêté. Le fichier d’origine sera conservé.',
    'Restore last backup': 'Restaurer la dernière sauvegarde',
    'Reset host settings': 'Réinitialiser les paramètres',
    'Reset host settings?': 'Réinitialiser les paramètres de l’hôte ?',
    'Review the defaults before starting the host.': 'Vérifiez les valeurs par défaut avant de démarrer l’hôte.',
    'Confirm access settings': 'Confirmer les paramètres d’accès',
    'Check guest access, trusted accounts and sharing options below before hosting.': 'Vérifiez l’accès des invités, les comptes de confiance et le partage avant de démarrer l’hôte.',
    'Guest access': 'Accès des invités',
    'Revoke the previous session in your Parsec account.': 'Révoquez la session précédente dans votre compte Parsec.',
    'Check your desktop keyring to remove the saved sign-in.': 'Supprimez les identifiants enregistrés dans le trousseau de clés du bureau.',
    'The old sign-in may return after restart.': 'L’ancien compte peut être réutilisé après le redémarrage.',
    'Language changes take effect next launch.': 'La langue changera au prochain lancement.',
    'Audio sharing off': 'Partage audio désactivé',
    'Selected apps': 'Applications sélectionnées',
    'All desktop audio': 'Tout le son du bureau',
    'Enable desktop audio in Access. Changing permissions stops the current share.': 'Activez le son du bureau dans Accès. Modifier les autorisations arrête le partage en cours.',
    'Apply audio changes before selecting applications.': 'Appliquez les réglages audio avant de choisir les applications.',
    'Load': 'Charger',
    'Load a profile, review the stream settings, then apply.': 'Chargez un profil, vérifiez les paramètres de diffusion, puis appliquez-les.',
    'Profile loaded. Review the stream settings before applying.': 'Profil chargé. Vérifiez les paramètres avant de les appliquer.',
    'Client can change host resolution': 'Le client peut changer la résolution de l’hôte',
    'Host resolution fixed': 'Résolution de l’hôte fixe',
    'Host mode': 'Mode de l’hôte',
    'Capture limit': 'Limite de capture',
    'Requested': 'Demandé',
    'Applied': 'Appliqué',
    'Refresh rate': 'Fréquence de rafraîchissement',
    'Display Settings': 'Paramètres d’affichage',
    'Display mode was not restored': 'Mode d’affichage non restauré',
    'Open Display Settings and select the previous resolution.': 'Dans les paramètres d’affichage, sélectionnez la résolution précédente.',
    'Check Display Settings.': 'Vérifiez les paramètres d’affichage.',
    'Enable a display.': 'Activez un écran.',
    'Check the uinput device for remote input.': 'Vérifiez le périphérique uinput pour la saisie distante.',
    'Available': 'Disponible',
    'Details': 'Détails',
    'Hide details': 'Masquer les détails',
    'Video': 'Vidéo',
    'Round trip': 'Aller-retour',
    'GPU-wide NVENC': 'NVENC du GPU',
    'GPU-wide latency': 'Latence du GPU',
    'GPU-wide streams': 'Flux du GPU',
    'Waiting for stream measurements…': 'En attente des mesures du flux…',
    'Median': 'Médiane',
    '{} samples': '{} mesures',
    'Software': 'Logiciel',
    'Source wait': 'Attente de la source',
    'Transfer': 'Transfert',
    'GPU wait': 'Attente du GPU',
    'Output collection': 'Récupération du résultat',
    'Target': 'Cible',
    'Could not open Parsec: {}': 'Impossible d’ouvrir Parsec\xa0: {}',
    'This native installation has its own installer. Use its original uninstaller to remove it.': 'Utilisez le programme de désinstallation d’origine pour supprimer cette installation native.',
    'View-only sharing cannot change the monitor mode.': 'Le mode lecture seule interdit le changement de résolution.',
    'Client mode changes require KDE Plasma.': 'Les changements de mode par le client nécessitent KDE Plasma.',
    'Plasma did not identify a unique monitor for this stream.': 'Plasma n’a pas pu identifier un seul écran pour ce flux.',
    'The monitor offers no other resolution for this encoder.': 'Aucune autre résolution pour cet encodeur.',
}
