# -*-coding:utf-8-*-
# Copyright (c) 2020 DJI.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License in the file LICENSE.txt or at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Local patch for the Orange Pi (aarch64, Python 3.12):
# The upstream module imports libmedia_codec, a prebuilt x86_64-only extension. The base driver only needs
# chassis/sensor APIs, so this file keeps the import graph working and fails loudly if video/audio is used.

from . import logger


_UNAVAILABLE = "video/audio decoding is not built for this platform (libmedia_codec is x86_64-only)"


class LiveView(object):

    def __init__(self, robot):
        self._robot = robot
        logger.warn("Liveview: video/audio disabled in this build")

    def __del__(self):
        self.stop()

    def stop(self):
        pass

    def start_video_stream(self, *args, **kwargs):
        raise NotImplementedError(_UNAVAILABLE)

    def stop_video_stream(self):
        return None

    def read_video_frame(self, *args, **kwargs):
        raise NotImplementedError(_UNAVAILABLE)

    def start_audio_stream(self, *args, **kwargs):
        raise NotImplementedError(_UNAVAILABLE)

    def stop_audio_stream(self):
        return None

    def read_audio_frame(self, *args, **kwargs):
        raise NotImplementedError(_UNAVAILABLE)
