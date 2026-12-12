"""
MIT License

Copyright (c) 2026 John Riggles [sudo_whoami]

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

from asyncio import run, to_thread
from os import getenv
from pathlib import Path
from threading import Thread

import rumps
from dotenv import load_dotenv
from httpx import HTTPStatusError, RequestError, get
from PyObjCTools import AppHelper

# TODO:
# - add option to change API key, refresh interval, and ZIP code from menu
# - add option to enable/disable notifications
# - notifications for when AQI exceeds a certain threshold
# - notifications for when AQI is updated
# - fallback icons for error states / no data
# - build & release


def get_env_file() -> Path | None:
    file_path = Path(__file__).resolve()
    candidate_paths: list[Path] = [
        file_path.parent / '.env',
        file_path.parent.parent / '.env',
        Path.cwd() / '.env',
    ]

    if (
        file_path.parent.name == 'Resources'
        and file_path.parent.parent.name == 'Contents'
    ):
        candidate_paths.append(file_path.parents[4] / '.env')

    for env_path in candidate_paths:
        if env_path.exists():
            return env_path

    return None


ENV_FILE = get_env_file()
if ENV_FILE is not None:
    load_dotenv(ENV_FILE)

AIRNOW_API_URL = 'https://www.airnowapi.org/aq/observation/current/ziplatlong/'
AIRNOW_API_KEY = getenv('AIRNOW_API_KEY', '')
ZIP_CODE = getenv('ZIP_CODE', '')
REFRESH_INTERVAL_SECONDS = int(getenv('REFRESH_INTERVAL_SECONDS', '3600'))
HAS_CONFIG = bool(AIRNOW_API_KEY and ZIP_CODE)


def get_assets_dir() -> Path:
    file_path = Path(__file__).resolve()
    candidate_roots = (file_path.parent, file_path.parent.parent)

    for root in candidate_roots:
        assets_dir = root / 'assets'
        if assets_dir.exists():
            return assets_dir

    return candidate_roots[0] / 'assets'


ASSETS_DIR = get_assets_dir()
APP_ICON = ASSETS_DIR / 'icons/appicon.png'


def update_aqi_icon(aqi: int) -> str:
    if aqi <= 50:
        return str(ASSETS_DIR / 'aqi_1@2x.png')
    if aqi <= 100:
        return str(ASSETS_DIR / 'aqi_2@2x.png')
    if aqi <= 150:
        return str(ASSETS_DIR / 'aqi_3@2x.png')
    if aqi <= 200:
        return str(ASSETS_DIR / 'aqi_4@2x.png')
    if aqi <= 300:
        return str(ASSETS_DIR / 'aqi_5@2x.png')
    return str(ASSETS_DIR / 'aqi_6@2x.png')


class AirQualityApp(rumps.App):
    def __init__(self) -> None:
        self._is_refreshing = False
        self.quality_item = rumps.MenuItem('Quality: ---')
        self.quality_item._menuitem.setEnabled_(False)
        self.pm2_5_item = rumps.MenuItem('PM2.5: ---')
        self.pm2_5_item._menuitem.setEnabled_(False)
        self.pm10_item = rumps.MenuItem('PM10: ---')
        self.pm10_item._menuitem.setEnabled_(False)
        self.ozone_item = rumps.MenuItem('Ozone: ---')
        self.ozone_item._menuitem.setEnabled_(False)
        super().__init__(
            'MAQI',
            title='AQI ---',
            icon=str(APP_ICON),
            menu=[
                self.quality_item,
                rumps.separator,
                self.pm2_5_item,
                self.pm10_item,
                self.ozone_item,
                rumps.separator,
                'Refresh',
            ],
            quit_button='Quit',
        )
        AppHelper.callAfter(self._set_idle_status)
        if HAS_CONFIG:
            AppHelper.callAfter(self.refresh)
        else:
            AppHelper.callAfter(self._set_missing_config_status)
        rumps.Timer(self.refresh, REFRESH_INTERVAL_SECONDS).start()

    def _set_idle_status(self) -> None:
        self.icon = str(APP_ICON)
        self.title = 'AQI ---'

    def _set_missing_config_status(self) -> None:
        self.icon = str(APP_ICON)
        self.title = 'AQI !'
        self.quality_item.title = 'Quality: Missing config'

    @rumps.clicked('Refresh')
    def refresh(self, _sender=None) -> None:
        if self._is_refreshing:
            return

        self._is_refreshing = True
        self.title = 'AQI ...'
        self.quality_item.title = 'Quality: Refreshing...'
        Thread(target=self._run_refresh, daemon=True).start()

    def _run_refresh(self) -> None:
        run(self._refresh_handler())

    def _set_invalid_response(self, message: str) -> None:
        self._is_refreshing = False
        rumps.alert('Invalid AQI response', message=message)
        self.title = 'AQI ?'
        self.quality_item.title = 'Quality: Unknown'

    def _set_missing_api_key(self, message: str) -> None:
        self._is_refreshing = False
        rumps.alert(message)
        self.icon = str(APP_ICON)
        self.title = 'AQI !'
        self.quality_item.title = 'Missing API key'

    def _set_http_error(self, status_code: int, reason_phrase: str) -> None:
        self._is_refreshing = False
        rumps.alert(
            'AirNow request failed',
            message=f'{status_code}: {reason_phrase}',
        )
        self.title = 'AQI Err'
        self.quality_item.title = 'Quality: Err'

    def _set_request_error(self, message: str) -> None:
        self._is_refreshing = False
        rumps.alert('Network error while fetching AQI', message=message)
        self.icon = str(APP_ICON)
        self.title = 'AQI Err'
        self.quality_item.title = 'Quality: Err'

    def _set_unexpected_error(self, message: str) -> None:
        self._is_refreshing = False
        rumps.alert('Unexpected error while refreshing AQI', message=message)
        self.title = 'AQI Err'
        self.quality_item.title = 'Quality: Err'

    def _apply_refresh_result(self, metrics: list[int], category: str) -> None:
        self._is_refreshing = False
        aqi, pm_2_5, pm_10, ozone = metrics
        self.icon = update_aqi_icon(aqi)
        self.title = f'AQI {aqi}'
        self.quality_item.title = f'Quality: {category}'
        self.pm2_5_item.title = f'PM2.5: {pm_2_5}'
        self.pm10_item.title = f'PM10: {pm_10}'
        self.ozone_item.title = f'Ozone: {ozone}'

    async def _refresh_handler(self) -> None:
        try:
            [aqi, pm_2_5, pm_10, ozone], cat = await self.get_air_quality()
            AppHelper.callAfter(
                self._apply_refresh_result,
                [aqi, pm_2_5, pm_10, ozone],
                cat,
            )
        except ValueError as e:
            AppHelper.callAfter(self._set_invalid_response, str(e))
        except RuntimeError as e:
            AppHelper.callAfter(self._set_missing_api_key, str(e))
        except HTTPStatusError as e:
            AppHelper.callAfter(
                self._set_http_error,
                e.response.status_code,
                e.response.reason_phrase,
            )
        except RequestError as e:
            AppHelper.callAfter(self._set_request_error, str(e))
        except Exception as e:
            AppHelper.callAfter(self._set_unexpected_error, str(e))
            raise

    @staticmethod
    async def get_air_quality() -> tuple[list[int], str]:
        if not AIRNOW_API_KEY:
            raise RuntimeError(
                'Missing AIRNOW_API_KEY in .env. '
                'Add AIRNOW_API_KEY=<your_key> and restart.'
            )
        if not ZIP_CODE:
            raise RuntimeError(
                'Missing ZIP_CODE in .env. '
                'Add ZIP_CODE=<your_zip> and restart.'
            )

        response = await to_thread(
            get,
            AIRNOW_API_URL,
            params={
                'format': 'application/json',
                'zipCode': ZIP_CODE,
                'API_KEY': AIRNOW_API_KEY,
            },
            timeout=25.0,
        )
        response.raise_for_status()

        if not (data := response.json()):
            raise ValueError(
                'No air quality data available for this ZIP code.'
            )

        pollutants = [
            data[0] if len(data) > 0 else {},  # PM2.5
            data[1] if len(data) > 1 else {},  # PM10
            data[2] if len(data) > 2 else {},  # Ozone
        ]
        aqi_values = [
            pollutant.get('nowcastAQI', -1) for pollutant in pollutants
        ]

        # find the most prevalent pollutant for AQI and category
        max_index = max(range(len(aqi_values)), key=lambda i: aqi_values[i])
        aqi = aqi_values[max_index]
        category = pollutants[max_index].get('aqiCategoryName')
        aqi_pm_2_5, aqi_pm_10, aqi_ozone = aqi_values

        if aqi == -1 or category is None:
            raise ValueError('AQI response did not include expected fields.')

        return (
            list(map(int, (aqi, aqi_pm_2_5, aqi_pm_10, aqi_ozone))),
            str(category),
        )


if __name__ == '__main__':
    app = AirQualityApp()
    app.run()
