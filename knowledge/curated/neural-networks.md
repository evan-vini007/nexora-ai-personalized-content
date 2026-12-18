---
title: Neural Networks and How They Learn
source: Nexora curated notes
---

# Neural Networks and How They Learn

## Structure

An artificial neural network is a machine learning model made of layers of connected units called neurons. A typical feed-forward network has an input layer, one or more hidden layers and an output layer. Each connection has a weight, and each neuron usually has a bias. A neuron computes a weighted sum of its inputs plus its bias and passes the result through an activation function such as ReLU, sigmoid or tanh. Non-linear activation functions allow the network to model non-linear relationships.

## How a neural network learns

A neural network learns by adjusting its weights and biases to reduce the error of its predictions on training data. Training repeats these steps:

1. Forward pass: input data flows through the network to produce a prediction.
2. Loss calculation: a loss function measures how far the prediction is from the correct answer, for example mean squared error for regression or cross-entropy for classification.
3. Backpropagation: the gradient of the loss with respect to every weight and bias is computed using the chain rule, working backwards from the output layer.
4. Parameter update: an optimizer such as gradient descent, stochastic gradient descent or Adam changes each parameter a small step in the direction that reduces the loss. The size of the step is controlled by the learning rate.

One complete pass over the training data is called an epoch. Training usually runs for many epochs, often on small batches of examples at a time (mini-batch training).

## Practical considerations

If the learning rate is too high, training can become unstable or diverge; if it is too low, training is slow. Neural networks can overfit, so techniques such as regularization, dropout and early stopping are commonly used. Deep learning refers to neural networks with many hidden layers.
