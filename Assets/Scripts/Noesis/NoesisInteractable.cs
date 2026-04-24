using UnityEngine;
using UnityEngine.Events;

public class NoesisInteractable : MonoBehaviour
{
    private NoesisObject noesisObject;

    [TextArea] public string interactPrompt = "";
    public string currentState = "default";

    public UnityEvent<string> onInteract;

    void OnEnable()
    {
        noesisObject = GetComponent<NoesisObject>();
        if (noesisObject != null)
            noesisObject.interactableComponents.Add(this);
    }

    void OnDisable()
    {
        if (noesisObject != null)
            noesisObject.interactableComponents.Remove(this);
    }
}
