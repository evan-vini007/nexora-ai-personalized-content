---
title: Machine Learning
source: Nexora curated notes
---

# Machine Learning

## Definition

Machine learning (ML) is a branch of artificial intelligence in which systems learn patterns from data in order to make predictions or decisions, instead of following only explicitly programmed rules. A machine learning model is trained on examples and then applied to new, unseen data.

## Artificial intelligence, machine learning and deep learning

Artificial intelligence (AI) is the broad field of building systems that perform tasks associated with human intelligence, such as reasoning, perception, language understanding and planning. Machine learning is a subset of AI. Deep learning is a subset of machine learning that uses neural networks with many layers. Not all AI uses machine learning: rule-based expert systems and search algorithms are also AI techniques.

## Types of machine learning

Supervised learning trains a model on labelled examples, where each input has a known correct output. Classification predicts a category (for example spam or not spam) and regression predicts a number (for example a house price).

Unsupervised learning finds structure in unlabelled data. Common tasks are clustering (grouping similar items, for example with k-means), dimensionality reduction (for example principal component analysis) and anomaly detection.

Reinforcement learning trains an agent to take actions in an environment so as to maximize a reward signal over time.

## Training and evaluation

Data is usually split into a training set, used to fit the model, and a separate test set (often also a validation set) used to estimate how well the model generalizes. Common metrics include accuracy, precision, recall and F1 score for classification, and mean squared error for regression.

## Machine learning is not 100% accurate

Machine learning models are not 100% accurate. Their predictions are based on statistical patterns in training data, so they make errors, especially on data that differs from what they were trained on. Model quality depends on the quantity and quality of the training data, the choice of model and features, and how well the model generalizes. Biased or unrepresentative training data can produce biased predictions.

## Overfitting and underfitting

Overfitting happens when a model learns the training data too closely, including its noise and random quirks, so it performs well on the training data but poorly on new data. It is more likely when the model is very complex relative to the amount of training data, when training runs for too long, or when there are many irrelevant features. Signs of overfitting include a large gap between training accuracy and validation accuracy.

Ways to reduce overfitting include collecting more training data, using a simpler model, regularization (such as L1 or L2 penalties), dropout in neural networks, early stopping, data augmentation and cross-validation.

Underfitting is the opposite: the model is too simple to capture the underlying pattern and performs poorly on both training and test data.
