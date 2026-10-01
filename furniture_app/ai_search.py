import torch
import numpy as np
from PIL import Image
from transformers import (
    CLIPModel,
    CLIPProcessor
)

MODEL_NAME = "openai/clip-vit-base-patch32"

processor = CLIPProcessor.from_pretrained(
    MODEL_NAME
)
model = CLIPModel.from_pretrained(
    MODEL_NAME
)
model.eval()

def get_image_embedding(image):
    image = image.convert("RGB")

    inputs = processor(
        images=image,
        return_tensors="pt"
    )

    with torch.no_grad():
        features = model.get_image_features(
            **inputs
        )

    # Handle model output across Transformers versions
    if hasattr(features, "pooler_output"):
        features = features.pooler_output

    if hasattr(features, "image_embeds"):
        features = features.image_embeds

    features = features / features.norm(
        p=2, dim=-1, keepdim=True
    )

    return features[0].cpu().numpy().tolist()

def similarity(embedding1, embedding2):
    a = np.asarray(embedding1, dtype=np.float32)
    b = np.asarray(embedding2, dtype=np.float32)

    return float(np.dot(a, b))