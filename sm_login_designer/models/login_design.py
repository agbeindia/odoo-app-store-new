# -*- coding: utf-8 -*-
import base64
import io
import json
import re
from urllib.parse import quote

from odoo import SUPERUSER_ID, _, api, models, tools
from odoo.exceptions import UserError
from odoo.tools.image import image_process
from odoo.tools.mimetypes import guess_mimetype
from PIL import Image

PARAM_SETTINGS = 'sm_login_designer.settings'
PARAM_IMAGE = 'sm_login_designer.bg_attachment_id'

DEFAULTS = {
    'alignment': 'default',
    'bg_type': 'default',
    'bg_color': '#714b67',
    'bg_url': '',
    'card_style': 'glass',
    'radius': 'rounded',
    'accent_custom': False,
    'accent': '#714b67',
    'headline': '',
    'tagline': '',
    'show_logo': True,
    'hide_db_manager': False,
}
CHOICES = {
    'alignment': ('default', 'left', 'middle', 'right'),
    'bg_type': ('default', 'color', 'image', 'url'),
    'card_style': ('glass', 'dark'),
    'radius': ('sharp', 'rounded'),
}
COLOR_KEYS = ('bg_color', 'accent')
TEXT_LIMITS = {'bg_url': 500, 'headline': 80, 'tagline': 160}

LOGO_MAX_WIDTH, LOGO_MAX_HEIGHT = 960, 240  # size of the logo image used by the card
LOGO_INLINE_LIMIT = 150 * 1024  # larger logos are fetched by URL instead of being embedded

_HEX_RE = re.compile(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$')


def _normalize_hex(value):
    value = value.lstrip('#')
    if len(value) == 3:
        value = ''.join(char * 2 for char in value)
    return '#' + value.lower()


def _coerce(key, value):
    """Return ``value`` as a safe value for ``key``, falling back to the default."""
    default = DEFAULTS[key]
    if isinstance(default, bool):
        return bool(value)
    if key in CHOICES:
        return value if value in CHOICES[key] else default
    if key in COLOR_KEYS:
        if isinstance(value, str) and _HEX_RE.match(value.strip()):
            return _normalize_hex(value.strip())
        return default
    return str(value or '').strip()[:TEXT_LIMITS[key]]


def _readable_text_color(hex_color):
    """Dark or white text, whichever reads better on ``hex_color``."""
    red, green, blue = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))

    def linear(channel):
        return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4

    luminance = 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue)
    return '#111827' if luminance > 0.45 else '#ffffff'


def _safe_css_url(url):
    """Allow only http(s) and root-relative URLs and neutralise anything that
    could break out of a CSS ``url("...")`` token."""
    if not url or not re.match(r'^(https?://|/(?!/))', url):
        return False
    return quote(url, safe="/:?&=%#@+,;~!*$-._")


def _svg_size(raw):
    """Width and height of an SVG logo, from its width/height attributes or its viewBox."""
    head = raw[:2048].decode('utf-8', 'ignore')
    tag = re.search(r'<svg\b[^>]*>', head, re.I | re.S)
    if not tag:
        return 0, 0
    tag = tag.group(0)

    def number(name):
        match = re.search(r'\b%s\s*=\s*["\']\s*([0-9.]+)\s*(?:px)?\s*["\']' % name, tag, re.I)
        return float(match.group(1)) if match else 0

    width, height = number('width'), number('height')
    if not (width and height):
        box = re.search(r'viewBox\s*=\s*["\']\s*[-0-9.]+[ ,]+[-0-9.]+[ ,]+([0-9.]+)[ ,]+([0-9.]+)', tag, re.I)
        if box:
            width, height = float(box.group(1)), float(box.group(2))
    return (round(width), round(height)) if width and height else (0, 0)


class SmLoginDesign(models.AbstractModel):
    _name = 'sm.login.design'
    _description = 'Login Page Style'

    # ------------------------------------------------------------------
    # Storage
    # ------------------------------------------------------------------
    @api.model
    def _get_settings(self):
        """Stored settings merged over the defaults and coerced to valid values."""
        raw = self.env['ir.config_parameter'].sudo().get_param(PARAM_SETTINGS)
        try:
            stored = json.loads(raw) if raw else {}
        except ValueError:
            stored = {}
        if not isinstance(stored, dict):
            stored = {}
        return {key: _coerce(key, stored.get(key, default)) for key, default in DEFAULTS.items()}

    @api.model
    def _set_settings(self, values):
        clean = {key: _coerce(key, values.get(key, default)) for key, default in DEFAULTS.items()}
        self.env['ir.config_parameter'].sudo().set_param(PARAM_SETTINGS, json.dumps(clean))

    @api.model
    def _get_background_attachment(self):
        attachment_id = self.env['ir.config_parameter'].sudo().get_param(PARAM_IMAGE)
        if not attachment_id or not attachment_id.isdigit():
            return self.env['ir.attachment']
        return self.env['ir.attachment'].sudo().browse(int(attachment_id)).exists()

    @api.model
    def _set_background_image(self, datas):
        """Store (or clear) the uploaded login background as a public attachment."""
        icp = self.env['ir.config_parameter'].sudo()
        attachment = self._get_background_attachment()
        if not datas:
            if attachment:
                attachment.unlink()
            icp.set_param(PARAM_IMAGE, False)
            return
        if isinstance(datas, str):
            datas = datas.encode()
        if attachment and attachment.datas == datas:
            return
        try:
            # keep the login page light: cap huge photos at 2560x1600
            processed = image_process(base64.b64decode(datas), size=(2560, 1600), quality=85)
        except (ValueError, OSError):
            raise UserError(_("The login background must be a valid image file."))
        vals = {
            'name': 'sm_login_designer_background',
            'type': 'binary',
            'public': True,
            'datas': base64.b64encode(processed),
        }
        if attachment:
            attachment.write(vals)
        else:
            attachment = self.env['ir.attachment'].sudo().create(vals)
        icp.set_param(PARAM_IMAGE, attachment.id)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    @tools.ormcache('company_id', 'stamp')
    def _logo_inline(self, company_id, stamp):
        """The company logo, resized for the card and ready to be embedded in the page as a
        ``data:`` URI, as ``(uri, width, height)``; False when it is too big or unreadable.

        Embedding it means the logo needs no request of its own: a request that fails (a
        dropped connection is never retried by the browser) or arrives late can no longer
        leave the login box without its logo, and the logo is there from the first paint.
        """
        data = self.env['res.company'].sudo().browse(company_id).logo
        if not data:
            return False
        try:
            raw = base64.b64decode(data)
            mimetype = guess_mimetype(raw)
            if mimetype == 'image/svg+xml':
                if len(raw) > LOGO_INLINE_LIMIT:
                    return False
                payload = raw
                width, height = _svg_size(raw)
            else:
                for size in ((LOGO_MAX_WIDTH, LOGO_MAX_HEIGHT), (640, 160)):
                    payload = image_process(raw, size=size)
                    if len(payload) <= LOGO_INLINE_LIMIT:
                        break
                else:
                    return False
                mimetype = guess_mimetype(payload)
                with Image.open(io.BytesIO(payload)) as image:
                    width, height = image.size
        except Exception:  # any unreadable logo simply falls back to the URL
            return False
        if not mimetype.startswith('image/'):
            return False
        return 'data:%s;base64,%s' % (mimetype, base64.b64encode(payload).decode()), width or 360, height or 90

    @tools.ormcache('company_id', 'stamp')
    def _logo_size(self, company_id, stamp):
        """Size (width, height) of the logo as delivered by /web/image at the requested
        maximum size, so the card can reserve exactly that space before the image has
        arrived (no empty gap and no jump when it appears). False when unknown (SVG...)."""
        data = self.env['res.company'].sudo().browse(company_id).logo
        if not data:
            return False
        try:
            raw = base64.b64decode(data)
            with Image.open(io.BytesIO(raw)) as image:
                width, height = image.size
        except (OSError, ValueError, Image.DecompressionBombError):
            width, height = _svg_size(raw) if 'raw' in locals() else (0, 0)
        if not width or not height:
            return False
        scale = min(1.0, LOGO_MAX_WIDTH / width, LOGO_MAX_HEIGHT / height)
        return max(1, round(width * scale)), max(1, round(height * scale))

    @api.model
    def _get_design(self):
        """Values consumed by the login layout template.

        Everything that ends up in markup (class names, inline CSS) is built
        here from validated values only.
        """
        cfg = self._get_settings()
        bg_type = cfg['bg_type']
        styles = []
        bg_image_url = False
        if bg_type == 'color':
            styles.append('background-color: %s' % cfg['bg_color'])
        elif bg_type in ('image', 'url'):
            image_url = False
            if bg_type == 'image':
                attachment = self._get_background_attachment()
                if attachment:
                    image_url = '/web/image/%d?unique=%s' % (attachment.id, attachment.checksum)
            else:
                image_url = _safe_css_url(cfg['bg_url'])
            if image_url:
                # shown by a lazy <img> layer: unlike a CSS background it never holds up
                # the page (and with it the login form) while a big picture downloads
                bg_image_url = image_url
            else:
                # an image mode without a usable image keeps the standard background
                bg_type = 'default'
        if cfg['accent_custom']:
            styles.append('--sm-brand: %s' % cfg['accent'])
            styles.append('--sm-on-brand: %s' % _readable_text_color(cfg['accent']))

        # Odoo's own login logo (/web/binary/company_logo) is a copy shrunk to 180px wide,
        # so wide logos stay small. The card uses the full logo instead, resized to at most
        # 960x240 (twice its largest display size) and never enlarged. Visitors may read
        # companies (base.access_res_company_public), so the public URL works.
        # Like Odoo's own route, a visitor who is not logged in gets the logo of the
        # superuser's company.
        if self.env.user._is_public():
            company = self.env['res.users'].sudo().browse(SUPERUSER_ID).company_id
        else:
            company = self.env.company
        logo_url = logo_style = False
        if company and company.sudo().logo:
            stamp = re.sub(r'\D', '', str(company.sudo().partner_id.write_date or ''))
            inline = self._logo_inline(company.id, stamp)
            if inline:
                logo_url, logo_width, logo_height = inline
            else:
                logo_url = '/web/image/res.company/%d/logo/%dx%d?unique=%s' % (company.id, LOGO_MAX_WIDTH, LOGO_MAX_HEIGHT, stamp)
                # unknown size (rare): reserve a typical wordmark shape rather than nothing
                logo_width, logo_height = self._logo_size(company.id, stamp) or (360, 90)
            # the box is the logo's exact shape: never wider than the card, never taller than the cap
            logo_style = ('aspect-ratio: %d / %d; width: min(%dpx, 90%%, calc(var(--sm-logo-maxh) * %d / %d))'
                          % (logo_width, logo_height, logo_width, logo_width, logo_height))

        # an uploaded image and an image URL are styled the same way
        bg_class = 'image' if bg_type in ('image', 'url') else bg_type
        classes = [
            'sm-login',
            'sm-login--%s' % cfg['alignment'],
            'sm-login--bg-%s' % bg_class,
            'sm-login--card-%s' % cfg['card_style'],
            'sm-login--radius-%s' % cfg['radius'],
        ]
        return {
            'classes': ' '.join(classes),
            'style': '; '.join(styles),
            'headline': cfg['headline'],
            'tagline': cfg['tagline'],
            'show_logo': cfg['show_logo'],
            'bg_image_url': bg_image_url,
            'logo_url': logo_url,
            'logo_style': logo_style,
            'hide_db_manager': cfg['hide_db_manager'],
        }
