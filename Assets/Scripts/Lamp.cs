using UnityEngine;

public class Lamp : MonoBehaviour
{
    private Light _light;

    public NoesisInteractable noesisInteractable;

    void Start()
    {
        _light = GetComponent<Light>();
    }

    public void Interact(string action)
    {
        if (action.ToLower().Contains("toggle"))
        {
            _light.enabled = !_light.enabled;
            noesisInteractable.currentState = _light.enabled ? "on" : "off";
        }
        else if (action.ToLower().Contains("on"))
        {
            _light.enabled = true;
            noesisInteractable.currentState = "on";
        }
        else if (action.ToLower().Contains("off"))
        {
            _light.enabled = false;
            noesisInteractable.currentState = "off";
        }
    }

    void OnEnable()
    {
        noesisInteractable.onInteract.AddListener(Interact);
    }

    void OnDisable()
    {
        noesisInteractable.onInteract.RemoveListener(Interact);
    }

}
