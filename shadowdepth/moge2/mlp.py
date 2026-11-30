# Adapted from MoGe (https://github.com/microsoft/MoGe), commit 74fbce0, file moge/model/modules/mlp.py.
# Copyright (c) Microsoft Corporation. MIT License (see LICENSE in this folder).
# Modified for ShadowDepth: none.

from typing import *
import itertools

import torch
from torch import nn


class MLP(nn.Sequential):
    def __init__(self, dims: Sequence[int]):
        nn.Sequential.__init__(self,
            *itertools.chain(*[
                (nn.Linear(dim_in, dim_out), nn.ReLU(inplace=True))
                    for dim_in, dim_out in zip(dims[:-2], dims[1:-1])
            ]),
            nn.Linear(dims[-2], dims[-1]),
        )
