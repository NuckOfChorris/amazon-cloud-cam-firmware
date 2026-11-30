# Licence of this directory

The files in this directory are changes to **U-Boot**, in the form of the source tree that Amazon published for the Cloud Cam (U-Boot 2016.09-rc1 with MediaTek's and Amazon's board code).

- `0001-bench-build.patch` is a diff against that tree. It contains lines of the tree as context.
- `apply_bench*.py` make the same changes by exact text match, one build at a time. They contain the lines they match on and the C code they insert.
- `bench.its` describes the signed image and follows the structure of the stock one.

U-Boot is licensed under the GNU General Public License, version 2 or (at your option) any later version. These files are derived from it and are licensed the same way: **GPL-2.0-or-later**. The MIT licence at the top of this repository does not apply to them.

    SPDX-License-Identifier: GPL-2.0-or-later

The text of the licence is in this repository, [LICENSES/GPL-2.0-or-later.txt](../../LICENSES/GPL-2.0-or-later.txt) (it is also in U-Boot's own source tree as `Licenses/gpl-2.0.txt`).

The source tree itself is not in this repository. Get it from Amazon's source code notices for the device; `README.md` here says which members of the archive are needed and how the build was done.
